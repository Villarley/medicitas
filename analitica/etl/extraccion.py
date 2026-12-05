"""E2-1 a E2-3: extracción incremental desde el OLTP a un lote crudo recuperable.

Orden de una extracción:
 1. Leer el checkpoint (último cambio_seq extraído y validado; 0 al inicio).
 2. Pedir el corte a la base (etl_tomar_corte: LOCK SHARE + último valor de la secuencia).
 3. Leer con Spark JDBC las citas con cambio_seq en (checkpoint, corte] y la foto
    completa de las dimensiones.
 4. Escribir todo en <lote>.tmp, releer y comparar conteos, escribir el manifiesto.
 5. Renombrar <lote>.tmp a <lote>. Recién ahí el lote existe.
 6. Avanzar el checkpoint al corte.

Si el proceso muere entre 4 y 5 queda un .tmp que se ignora y el checkpoint no
se movió: la próxima corrida vuelve a leer la misma ventana (más lo nuevo).
Si muere entre 5 y 6 queda un lote completo y el checkpoint viejo: la próxima
corrida relee esa ventana; los duplicados los resuelve la versión de la cita.
"""
from __future__ import annotations

import shutil
from datetime import datetime

import psycopg
from pyspark.sql import DataFrame, SparkSession

from . import esquemas
from .archivos import ahora_iso, escribir_json, leer_json, punto_de_falla, renombrar
from .config import Entorno, env
from .lotes import MANIFIESTO, ruta_lote


def leer_checkpoint(ent: Entorno) -> dict:
    return leer_json(ent.checkpoint, {"ultimo_seq": 0, "lote_id": None, "actualizado_en": None})


def tomar_corte() -> tuple[int, datetime]:
    # autocommit: el candado se suelta al terminar la sentencia.
    with psycopg.connect(env("OLTP_DSN_ETL"), autocommit=True) as conn:
        corte, tomado_en = conn.execute("SELECT corte, tomado_en FROM etl_tomar_corte()").fetchone()
    return int(corte), tomado_en


def _jdbc(spark: SparkSession, consulta: str) -> DataFrame:
    return (
        spark.read.format("jdbc")
        .option("url", env("OLTP_JDBC_URL"))
        .option("user", "medicitas_etl")
        .option("password", env("ETL_DB_PASSWORD"))
        .option("driver", "org.postgresql.Driver")
        .option("query", consulta)
        .option("fetchsize", "5000")
        .load()
    )


def _conformar(df: DataFrame, esquema) -> DataFrame:
    """Deja el DataFrame exactamente con el esquema crudo declarado (orden y tipos)."""
    return df.select([df[c.name].cast(c.dataType).alias(c.name) for c in esquema.fields])


def extraer(spark: SparkSession, ent: Entorno, modo: str = "incremental") -> dict | None:
    ckpt = leer_checkpoint(ent)
    desde = int(ckpt["ultimo_seq"])
    if modo == "inicial" and desde > 0:
        raise RuntimeError(
            f"La carga inicial ya se hizo (checkpoint en {desde}). Para rehacer todo: make limpiar-analitica")

    corte, tomado_en = tomar_corte()
    if corte <= desde:
        print(f"Sin cambios desde cambio_seq={desde}")
        return None

    lote_id = f"L{tomado_en.strftime('%Y%m%dT%H%M%S')}_{desde:012d}_{corte:012d}"
    final = ruta_lote(ent, lote_id)
    tmp = final.with_name(final.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)  # resto de un intento anterior con el mismo corte
    tmp.mkdir(parents=True)

    tablas = {"cita": _jdbc(spark, esquemas.CONSULTA_CITA.format(desde=desde, hasta=corte))}
    tablas.update({n: _jdbc(spark, q) for n, q in esquemas.CONSULTAS_DIMENSION.items()})

    conteos = {}
    for nombre, df in tablas.items():
        df = _conformar(df, esquemas.CRUDOS[nombre])
        # Una sola lectura JDBC por tabla: se escribe y luego se cuenta lo escrito.
        df.coalesce(1).write.mode("errorifexists").parquet(str(tmp / nombre))
        conteos[nombre] = spark.read.schema(esquemas.CRUDOS[nombre]).parquet(str(tmp / nombre)).count()
        if nombre == "cita":
            punto_de_falla("extraccion_escritura")

    # Validación del lote antes de darlo por listo: todo cambio_seq dentro de la ventana.
    fuera = (spark.read.parquet(str(tmp / "cita"))
             .where(f"cambio_seq <= {desde} OR cambio_seq > {corte} OR cambio_seq IS NULL").count())
    if fuera:
        raise RuntimeError(f"Lote {lote_id}: {fuera} citas fuera de la ventana; no se publica")

    manifiesto = {
        "lote_id": lote_id,
        "origen": "oltp",
        "modo": modo,
        "ventana": {"desde": desde, "hasta": corte},
        "corte_tomado_en": tomado_en.isoformat(),
        "esquema": {n: esquemas.CRUDOS[n].jsonValue() for n in tablas},
        "conteos": conteos,
        "estado": "completo",
        "creado_en": ahora_iso(),
    }
    escribir_json(tmp / MANIFIESTO, manifiesto)
    renombrar(tmp, final)
    punto_de_falla("extraccion_antes_checkpoint")
    escribir_json(ent.checkpoint, {"ultimo_seq": corte, "lote_id": lote_id, "actualizado_en": ahora_iso()})
    print(f"Lote {lote_id}: {conteos['cita']} citas en ({desde}, {corte}]")
    return manifiesto


def registrar_lote_externo(spark: SparkSession, ent: Entorno, lote_id: str, tablas: dict[str, DataFrame],
                           ventana: tuple[int, int]) -> dict:
    """Escribe un lote que no viene del OLTP (conjunto de control, datos de rendimiento)
    con el mismo formato y el mismo protocolo .tmp -> renombrado."""
    final = ruta_lote(ent, lote_id)
    if final.exists():
        return leer_json(final / MANIFIESTO)
    tmp = final.with_name(final.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    conteos = {}
    for nombre, df in tablas.items():
        _conformar(df, esquemas.CRUDOS[nombre]).coalesce(1).write.parquet(str(tmp / nombre))
        conteos[nombre] = spark.read.parquet(str(tmp / nombre)).count()
    manifiesto = {
        "lote_id": lote_id, "origen": "externo", "modo": "externo",
        "ventana": {"desde": ventana[0], "hasta": ventana[1]}, "corte_tomado_en": None,
        "esquema": {n: esquemas.CRUDOS[n].jsonValue() for n in tablas},
        "conteos": conteos, "estado": "completo", "creado_en": ahora_iso(),
    }
    escribir_json(tmp / MANIFIESTO, manifiesto)
    renombrar(tmp, final)
    return manifiesto

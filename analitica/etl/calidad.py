"""Validación de staging antes de publicar (E2-7 y E2-8).

El catálogo no impone unicidad ni llaves foráneas, así que el ETL las revisa
acá sobre lo que se va a publicar. Si una regla falla no se publica nada.
"""
from __future__ import annotations

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from . import esquemas
from .archivos import ahora_iso, escribir_json, leer_json
from .config import Entorno
from .transformacion import MANIFIESTO_STAGING, ruta_staging

REPORTE = "_validacion.json"


def validar(spark: SparkSession, ent: Entorno, aplicacion_id: str) -> dict:
    destino = ruta_staging(ent, aplicacion_id)
    m = leer_json(destino / MANIFIESTO_STAGING)
    if not m:
        raise RuntimeError(f"No hay staging completo para {aplicacion_id}")

    checks: dict[str, dict] = {}

    def check(nombre: str, ok: bool, detalle) -> None:
        checks[nombre] = {"ok": bool(ok), "detalle": detalle}

    meses = list(m["particiones"].keys())
    dims = {n: spark.read.parquet(str(destino / n)) for n in ("dim_clinica", "dim_servicio", "dim_profesional")}
    actual = {n: spark.table(ent.tabla(n)) for n in dims}
    tabla = spark.table(ent.tabla("hechos_cita"))

    if meses and (destino / "hechos_cita").exists() and any((destino / "hechos_cita").rglob("*.parquet")):
        h = spark.read.schema(esquemas.HECHOS_CITA).parquet(str(destino / "hechos_cita"))
    else:
        h = spark.createDataFrame([], esquemas.HECHOS_CITA)
    h = h.persist()

    # 1. Conteo por partición igual al que calculó la transformación.
    por_mes = {r[0]: r[1] for r in h.groupBy("mes_atencion").count().collect()}
    distintos = {k: (v, por_mes.get(k, 0)) for k, v in m["particiones"].items() if por_mes.get(k, 0) != v}
    check("conteo_por_particion", not distintos, distintos)

    # 2. Una fila por cita (granularidad del hecho).
    dup = h.groupBy("cita_id").count().where("count > 1").count()
    check("cita_unica_en_staging", dup == 0, dup)

    # 3. Campos obligatorios.
    obligatorias = [c.name for c in esquemas.HECHOS_CITA.fields if not c.nullable]
    nulos = h.where(" OR ".join(f"`{c}` IS NULL" for c in obligatorias)).count()
    check("obligatorios_no_nulos", nulos == 0, nulos)

    # 4. Referencias de hechos a dimensiones.
    fechas = spark.table(ent.tabla("dim_fecha")).select("fecha_sk")
    huerfanos = {
        "clinica": h.join(dims["dim_clinica"], "clinica_sk", "left_anti").count(),
        "profesional": h.join(dims["dim_profesional"], "profesional_sk", "left_anti").count(),
        "servicio": h.join(dims["dim_servicio"], "servicio_sk", "left_anti").count(),
        "fecha_atencion": h.join(fechas, h.fecha_atencion_sk == fechas.fecha_sk, "left_anti").count(),
        "fecha_creacion": h.join(fechas, h.fecha_creacion_sk == fechas.fecha_sk, "left_anti").count(),
    }
    check("referencias_a_dimensiones", sum(huerfanos.values()) == 0, huerfanos)

    # 5. La cita no puede quedar también en una partición que no se reconstruye.
    otras = tabla.where(~F.col("mes_atencion").isin(meses)) if meses else tabla
    en_otras = h.join(otras.select("cita_id"), "cita_id", "left_semi").count()
    check("cita_unica_en_warehouse", en_otras == 0, en_otras)

    # 6. Ninguna cita que ya estaba en una partición afectada se pierde.
    if m["modo"] == "reprocesar":
        previas = tabla.where(F.col("mes_atencion").isin(meses)).where(
            ~F.col("mes_atencion").between(m["rango"][0], m["rango"][1]))
    else:
        previas = tabla.where(F.col("mes_atencion").isin(meses)) if meses else tabla.limit(0)
    perdidas = previas.join(h, "cita_id", "left_anti").count()
    check("sin_citas_perdidas", perdidas == 0, perdidas)

    # 7. Ninguna versión retrocede.
    retro = (h.alias("n").join(tabla.alias("v"), "cita_id")
             .where(F.col("n.version_aplicada") < F.col("v.version_aplicada")).count())
    check("sin_retroceso_de_version", retro == 0, retro)

    # 8. Dimensiones: clave sustituta única y estable.
    for n, sk, nat in (("dim_clinica", "clinica_sk", "clinica_id"), ("dim_servicio", "servicio_sk", "servicio_id")):
        d = dims[n]
        rep_sk = d.groupBy(sk).count().where("count > 1").count()
        rep_nat = d.groupBy(nat).count().where("count > 1").count()
        cambiadas = (actual[n].alias("v").join(d.alias("n"), nat)
                     .where(F.col(f"v.{sk}") != F.col(f"n.{sk}")).count())
        check(f"{n}_claves", rep_sk == 0 and rep_nat == 0 and cambiadas == 0,
              {"sk_repetidas": rep_sk, "naturales_repetidas": rep_nat, "sk_cambiadas": cambiadas})

    # 9. SCD2: claves únicas y estables por versión, una versión actual, sin solapes.
    p = dims["dim_profesional"]
    rep_sk = p.groupBy("profesional_sk").count().where("count > 1").count()
    cambiadas = (actual["dim_profesional"].alias("v").join(p.alias("n"), "profesional_sk")
                 .where((F.col("v.profesional_id") != F.col("n.profesional_id"))
                        | (F.col("v.vigente_desde") != F.col("n.vigente_desde"))).count())
    perdidas_v = actual["dim_profesional"].join(p, "profesional_sk", "left_anti").count()
    actuales = p.where("es_actual").groupBy("profesional_id").count().where("count <> 1").count()
    sin_actual = p.select("profesional_id").distinct().join(
        p.where("es_actual").select("profesional_id"), "profesional_id", "left_anti").count()
    a, b = p.alias("a"), p.alias("b")
    solapes = (a.join(b, (F.col("a.profesional_id") == F.col("b.profesional_id"))
                      & (F.col("a.profesional_sk") < F.col("b.profesional_sk"))
                      & (F.col("a.vigente_desde") < F.col("b.vigente_hasta"))
                      & (F.col("b.vigente_desde") < F.col("a.vigente_hasta"))).count())
    invertidas = p.where("vigente_hasta <= vigente_desde").count()
    check("dim_profesional_scd2",
          rep_sk == 0 and cambiadas == 0 and perdidas_v == 0 and actuales == 0 and sin_actual == 0
          and solapes == 0 and invertidas == 0,
          {"sk_repetidas": rep_sk, "versiones_alteradas": cambiadas, "versiones_perdidas": perdidas_v,
           "profesionales_con_mas_de_una_actual": actuales, "sin_version_actual": sin_actual,
           "solapes": solapes, "intervalos_invertidos": invertidas})

    h.unpersist()
    aprobado = all(c["ok"] for c in checks.values())
    reporte = {"aplicacion_id": aplicacion_id, "aprobado": aprobado, "checks": checks, "validado_en": ahora_iso()}
    escribir_json(destino / REPORTE, reporte)
    if not aprobado:
        fallidos = {k: v for k, v in checks.items() if not v["ok"]}
        raise RuntimeError(f"Validación de staging fallida, no se publica: {fallidos}")
    print(f"Staging {aplicacion_id} validado: {len(checks)} reglas")
    return reporte

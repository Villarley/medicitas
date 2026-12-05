"""E2-8: publicación recuperable de particiones y dimensiones.

Principio: nunca se sobrescribe un directorio visible. Cada versión de una
partición o de una dimensión vive en su propio directorio (v_<aplicacion>) y se
publica cambiando la ubicación en el metastore. Un cambio de ubicación es
atómico para esa partición; para que varias particiones cambien "juntas":

 1. Se mueven los directorios de staging a su lugar final (todavía invisibles).
 2. Se escribe el diario /control/publicaciones/<aplicacion>.json con cada
    cambio (ubicación anterior y nueva) en estado pendiente.
 3. Se pone la bandera ctl_estado_capa en 'publicando': las vistas de Superset
    fallan a propósito desde este momento.
 4. Se aplica cada cambio y se marca en el diario.
 5. Se marcan los lotes como aplicados, se registra la ejecución y se vuelve a
    'disponible' con la hora de la última carga.

Recuperación (recuperar): si un diario quedó a medias y todos los directorios
nuevos existen, se completa (rehacer un SET LOCATION no cambia nada). Si falta
alguno, se revierten los cambios hechos usando las ubicaciones anteriores. En
los dos casos la bandera vuelve a 'disponible' solo al final.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql.utils import AnalysisException

from . import catalogo, esquemas
from .archivos import ahora, ahora_iso, escribir_json, leer_json, punto_de_falla, renombrar
from .cache_superset import invalidar as invalidar_cache
from .calidad import REPORTE
from .config import Entorno
from .lotes import aplicados
from .transformacion import MANIFIESTO_STAGING, ruta_staging

TERMINADOS = ("completado", "revertido")


def _ubicacion_tabla(spark: SparkSession, tabla: str) -> str:
    filas = spark.sql(f"DESCRIBE FORMATTED {tabla}").collect()
    return next(r.data_type for r in filas if r.col_name == "Location").replace("file:", "")


def _particiones(spark: SparkSession, tabla: str) -> set[str]:
    return {r[0] for r in spark.sql(f"SHOW PARTITIONS {tabla}").collect()}


def _ubicacion_particion(spark: SparkSession, tabla: str, columna: str, valor: str) -> str | None:
    if f"{columna}={valor}" not in _particiones(spark, tabla):
        return None
    try:
        filas = spark.sql(f"DESCRIBE FORMATTED {tabla} PARTITION (`{columna}`='{valor}')").collect()
    except AnalysisException:
        return None
    for r in filas:
        if r.col_name == "Location":
            return r.data_type.replace("file:", "")
    return None


def _aplicar_cambio(spark: SparkSession, c: dict, hacia: str) -> None:
    """hacia = 'nueva' para publicar, 'anterior' para revertir."""
    destino = c[hacia]
    if c["tipo"] == "tabla":
        spark.sql(f"ALTER TABLE {c['tabla']} SET LOCATION '{destino}'")
    else:
        spec = f"(`{c['columna']}`='{c['valor']}')"
        if destino is None:  # al revertir una partición que antes no existía
            spark.sql(f"ALTER TABLE {c['tabla']} DROP IF EXISTS PARTITION {spec}")
        elif _ubicacion_particion(spark, c["tabla"], c["columna"], c["valor"]) is None:
            spark.sql(f"ALTER TABLE {c['tabla']} ADD IF NOT EXISTS PARTITION {spec} LOCATION '{destino}'")
        else:
            spark.sql(f"ALTER TABLE {c['tabla']} PARTITION {spec} SET LOCATION '{destino}'")
    spark.catalog.refreshTable(c["tabla"])


def _ruta_diario(ent: Entorno, aplicacion_id: str) -> Path:
    return ent.publicaciones / f"{aplicacion_id}.json"


def diarios_abiertos(ent: Entorno) -> list[dict]:
    if not ent.publicaciones.exists():
        return []
    salida = []
    for f in sorted(ent.publicaciones.glob("*.json")):
        d = leer_json(f)
        if d and d["estado"] not in TERMINADOS:
            salida.append(d)
    return salida


def _mover(origen: Path, destino: Path) -> None:
    if destino.exists():
        return  # ya se movió en un intento anterior
    renombrar(origen, destino)


def publicar(spark: SparkSession, ent: Entorno, aplicacion_id: str, modo: str = "incremental",
             inicio=None) -> dict:
    recuperar(spark, ent)
    previo = leer_json(_ruta_diario(ent, aplicacion_id))
    if previo and previo["estado"] == "completado":
        print(f"{aplicacion_id} ya estaba publicada (reintento o recuperación previa)")
        return previo
    staging = ruta_staging(ent, aplicacion_id)
    m = leer_json(staging / MANIFIESTO_STAGING)
    v = leer_json(staging / REPORTE)
    if not m or not v or not v.get("aprobado"):
        raise RuntimeError(f"{aplicacion_id}: staging sin validar; no se publica")

    estado_previo = catalogo.leer_estado(spark, ent)
    sufijo = f"v_{aplicacion_id}"
    cambios = []

    # 1. Mover a su lugar final, todavía sin referenciar.
    hechos = ent.tabla("hechos_cita")
    for mes in m["particiones"]:
        nueva = ent.ubicacion_tabla("hechos_cita") / f"mes_atencion={mes}" / sufijo
        origen = staging / "hechos_cita" / f"mes_atencion={mes}"
        if not origen.exists() and not nueva.exists():
            origen.mkdir(parents=True)
        _mover(origen, nueva)
        cambios.append({"tipo": "particion", "tabla": hechos, "columna": "mes_atencion", "valor": mes,
                        "anterior": _ubicacion_particion(spark, hechos, "mes_atencion", mes),
                        "nueva": str(nueva), "estado": "pendiente"})
    for dim in ("dim_clinica", "dim_servicio", "dim_profesional"):
        nueva = ent.ubicacion_tabla(dim) / sufijo
        _mover(staging / dim, nueva)
        cambios.append({"tipo": "tabla", "tabla": ent.tabla(dim), "anterior": _ubicacion_tabla(spark, ent.tabla(dim)),
                        "nueva": str(nueva), "estado": "pendiente"})
    cq = ent.ubicacion_tabla("cuarentena") / f"aplicacion_id={aplicacion_id}"
    _mover(staging / "cuarentena", cq)
    cambios.append({"tipo": "particion", "tabla": ent.tabla("cuarentena"), "columna": "aplicacion_id",
                    "valor": aplicacion_id, "anterior": None, "nueva": str(cq), "estado": "pendiente"})

    diario = {
        "aplicacion_id": aplicacion_id, "modo": modo, "lotes": m["lotes"], "metricas": m["metricas"],
        "particiones": m["particiones"], "estado": "preparado", "cambios": cambios,
        "validacion": {k: c["ok"] for k, c in v["checks"].items()},
        "ultima_carga_previa": str(estado_previo.get("ultima_carga_en")) if estado_previo.get("ultima_carga_en") else None,
        "ultima_completa_previa": estado_previo.get("ultima_aplicacion_completa"),
        "inicio": inicio or ahora_iso(), "actualizado_en": ahora_iso(),
    }
    escribir_json(_ruta_diario(ent, aplicacion_id), diario)

    # 2. Bloquear consultas analíticas y vaciar la caché de Superset.
    catalogo.escribir_estado(spark, ent, "publicando", aplicacion_id, estado_previo.get("ultima_carga_en"),
                             estado_previo.get("ultima_aplicacion_completa"))
    invalidar_cache(ent)
    diario["estado"] = "publicando"
    escribir_json(_ruta_diario(ent, aplicacion_id), diario)

    # 3. Cambios uno por uno, cada uno anotado en el diario.
    for i, c in enumerate(diario["cambios"]):
        _aplicar_cambio(spark, c, "nueva")
        c["estado"] = "publicado"
        diario["actualizado_en"] = ahora_iso()
        escribir_json(_ruta_diario(ent, aplicacion_id), diario)
        if i == 0:
            punto_de_falla("publicacion_parcial")

    return _cerrar(spark, ent, diario)


def _cerrar(spark: SparkSession, ent: Entorno, diario: dict) -> dict:
    """Pasos finales de una publicación con todos los cambios hechos. Idempotente."""
    aplicacion_id = diario["aplicacion_id"]
    diario["estado"] = "aplicado"
    escribir_json(_ruta_diario(ent, aplicacion_id), diario)

    hechos_lotes = aplicados(ent) | set(diario["lotes"])
    escribir_json(ent.aplicacion, {"aplicados": sorted(hechos_lotes), "actualizado_en": ahora_iso()})

    _registrar_ejecucion(spark, ent, diario, "completada")
    fin = ahora()
    catalogo.escribir_estado(spark, ent, "disponible", aplicacion_id, fin, aplicacion_id)
    diario["estado"] = "completado"
    diario["fin"] = fin.isoformat(timespec="seconds")
    escribir_json(_ruta_diario(ent, aplicacion_id), diario)
    invalidar_cache(ent)
    shutil.rmtree(ruta_staging(ent, aplicacion_id), ignore_errors=True)
    print(f"Publicada {aplicacion_id}: particiones {list(diario['particiones'])}")
    return diario


def _registrar_ejecucion(spark: SparkSession, ent: Entorno, diario: dict, estado: str) -> None:
    from datetime import datetime
    tabla = ent.tabla("ctl_ejecucion")
    ub = ent.ubicacion_tabla("ctl_ejecucion") / f"aplicacion_id={diario['aplicacion_id']}"
    if ub.exists():
        shutil.rmtree(ub)
    met = diario.get("metricas", {})
    inicio = datetime.fromisoformat(diario["inicio"])
    fin = ahora()
    fila = [(diario["modo"], ",".join(diario["lotes"]), met.get("leidos"), met.get("validos"), met.get("rechazados"),
             met.get("descartados"), met.get("aplicados"), ",".join(diario["particiones"]), inicio, fin,
             (fin - inicio).total_seconds(), estado)]
    esquema = esquemas.CTL_EJECUCION
    sin_part = type(esquema)([f for f in esquema.fields if f.name != "aplicacion_id"])
    spark.createDataFrame(fila, sin_part).coalesce(1).write.parquet(str(ub))
    spark.sql(f"ALTER TABLE {tabla} ADD IF NOT EXISTS PARTITION (aplicacion_id='{diario['aplicacion_id']}') "
              f"LOCATION '{ub}'")
    spark.catalog.refreshTable(tabla)


def recuperar(spark: SparkSession, ent: Entorno) -> list[dict]:
    """Completa o revierte cualquier publicación que haya quedado a medias."""
    resultado = []
    for diario in diarios_abiertos(ent):
        aplicacion_id = diario["aplicacion_id"]
        faltan = [c["nueva"] for c in diario["cambios"] if not Path(c["nueva"]).exists()]
        catalogo.escribir_estado(spark, ent, "publicando", aplicacion_id, None, diario.get("ultima_completa_previa"))
        invalidar_cache(ent)
        if not faltan:
            print(f"Recuperación de {aplicacion_id}: se completa (todos los directorios nuevos existen)")
            for c in diario["cambios"]:
                _aplicar_cambio(spark, c, "nueva")
                c["estado"] = "publicado"
            diario["recuperacion"] = {"accion": "completar", "en": ahora_iso()}
            _cerrar(spark, ent, diario)
        else:
            print(f"Recuperación de {aplicacion_id}: se revierte (faltan {faltan})")
            for c in reversed(diario["cambios"]):
                if c["estado"] == "publicado":
                    _aplicar_cambio(spark, c, "anterior")
                    c["estado"] = "revertido"
            from datetime import datetime
            previa = diario.get("ultima_carga_previa")
            catalogo.escribir_estado(spark, ent, "disponible", aplicacion_id,
                                     datetime.fromisoformat(previa) if previa else None,
                                     diario.get("ultima_completa_previa"))
            diario["estado"] = "revertido"
            diario["recuperacion"] = {"accion": "revertir", "faltaban": faltan, "en": ahora_iso()}
            escribir_json(_ruta_diario(ent, aplicacion_id), diario)
            invalidar_cache(ent)
        resultado.append({"aplicacion_id": aplicacion_id, "accion": diario["recuperacion"]["accion"]})
    return resultado

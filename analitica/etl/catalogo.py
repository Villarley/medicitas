"""DDL del catálogo: bases, tablas Parquet registradas en Hive Metastore y vistas.

Las tablas son tablas Parquet de Spark con LOCATION explícita (externas para el
metastore). El metastore guarda esquema, ubicación y particiones; los datos
viven en el volumen compartido. Nada de esto impone unicidad ni llaves: eso lo
valida el ETL (ver calidad.py).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from pyspark.sql import SparkSession

from . import esquemas
from .archivos import ahora
from .config import Entorno

TABLAS = {
    "hechos_cita": (esquemas.HECHOS_CITA, "mes_atencion"),
    "dim_clinica": (esquemas.DIM_CLINICA, None),
    "dim_servicio": (esquemas.DIM_SERVICIO, None),
    "dim_profesional": (esquemas.DIM_PROFESIONAL, None),
    "dim_fecha": (esquemas.DIM_FECHA, None),
    "cuarentena": (esquemas.CUARENTENA, "aplicacion_id"),
    "ctl_estado_capa": (esquemas.CTL_ESTADO_CAPA, None),
    "ctl_ejecucion": (esquemas.CTL_EJECUCION, "aplicacion_id"),
}

FECHA_MIN = date(2020, 1, 1)
FECHA_MAX = date(2035, 12, 31)
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def _ddl_columnas(esquema, particion):
    cols = [c for c in esquema.fields if c.name != particion]
    if particion:
        cols.append(next(c for c in esquema.fields if c.name == particion))
    return ", ".join(f"`{c.name}` {c.dataType.simpleString()}" for c in cols)


def existe_tabla(spark: SparkSession, ent: Entorno, nombre: str) -> bool:
    return spark.catalog.tableExists(nombre, ent.db)


def inicializar(spark: SparkSession, ent: Entorno) -> None:
    """Crea lo que falte. Correrlo dos veces no cambia nada."""
    for d in (ent.lotes, ent.staging, ent.warehouse, ent.control, ent.publicaciones, ent.ejecuciones):
        d.mkdir(parents=True, exist_ok=True)
    # El metastore monta el volumen en solo lectura: los directorios los crea el ETL.
    ubicacion_bi = ent.raiz / "warehouse" / f"{ent.db_bi}.db"
    ubicacion_bi.mkdir(parents=True, exist_ok=True)
    spark.sql(f"CREATE DATABASE IF NOT EXISTS {ent.db} LOCATION '{ent.warehouse}'")
    spark.sql(f"CREATE DATABASE IF NOT EXISTS {ent.db_bi} LOCATION '{ubicacion_bi}'")

    for nombre, (esquema, particion) in TABLAS.items():
        if existe_tabla(spark, ent, nombre):
            continue
        if particion:
            ubicacion = ent.ubicacion_tabla(nombre)
            ubicacion.mkdir(parents=True, exist_ok=True)
            spark.sql(f"CREATE TABLE {ent.tabla(nombre)} ({_ddl_columnas(esquema, particion)}) "
                      f"USING parquet PARTITIONED BY (`{particion}`) LOCATION '{ubicacion}'")
        else:
            # Tablas sin partición: cada versión en su propio directorio. Se
            # publican cambiando la LOCATION, nunca sobrescribiendo archivos.
            ubicacion = ent.ubicacion_tabla(nombre) / "v_inicial"
            spark.createDataFrame([], esquema).coalesce(1).write.mode("overwrite").parquet(str(ubicacion))
            spark.sql(f"CREATE TABLE {ent.tabla(nombre)} ({_ddl_columnas(esquema, None)}) "
                      f"USING parquet LOCATION '{ubicacion}'")

    _llenar_dim_fecha(spark, ent)
    _estado_inicial(spark, ent)
    crear_vistas(spark, ent)


def _llenar_dim_fecha(spark: SparkSession, ent: Entorno) -> None:
    if spark.table(ent.tabla("dim_fecha")).limit(1).count() > 0:
        return
    filas = []
    d = FECHA_MIN
    while d <= FECHA_MAX:
        filas.append((int(d.strftime("%Y%m%d")), d, d.year, (d.month - 1) // 3 + 1, d.month,
                      d.strftime("%Y-%m"), d.day, d.isoweekday(), DIAS[d.weekday()], d.isoweekday() >= 6))
        d += timedelta(days=1)
    ubicacion = ent.ubicacion_tabla("dim_fecha") / "v_1"
    spark.createDataFrame(filas, esquemas.DIM_FECHA).coalesce(1).write.mode("overwrite").parquet(str(ubicacion))
    spark.sql(f"ALTER TABLE {ent.tabla('dim_fecha')} SET LOCATION '{ubicacion}'")


def _estado_inicial(spark: SparkSession, ent: Entorno) -> None:
    if spark.table(ent.tabla("ctl_estado_capa")).limit(1).count() > 0:
        return
    escribir_estado(spark, ent, "disponible", None, None, None)


def escribir_estado(spark, ent: Entorno, estado: str, aplicacion_id, ultima_carga_en, ultima_completa) -> None:
    """Cambia la bandera de la capa. Archivo nuevo + SET LOCATION: el cambio es atómico."""
    marca = ahora()
    ubicacion = ent.ubicacion_tabla("ctl_estado_capa") / f"v_{marca.strftime('%Y%m%dT%H%M%S%f')}"
    fila = [(estado, aplicacion_id, marca, ultima_carga_en, ultima_completa)]
    spark.createDataFrame(fila, esquemas.CTL_ESTADO_CAPA).coalesce(1).write.mode("errorifexists").parquet(str(ubicacion))
    spark.sql(f"ALTER TABLE {ent.tabla('ctl_estado_capa')} SET LOCATION '{ubicacion}'")


def leer_estado(spark, ent: Entorno) -> dict:
    filas = spark.table(ent.tabla("ctl_estado_capa")).collect()
    return filas[0].asDict() if filas else {}


def crear_vistas(spark: SparkSession, ent: Entorno) -> None:
    """Vistas que consume Superset. Fallan a propósito mientras la capa se publica.

    assert_true se evalúa sobre la única fila de ctl_estado_capa: si el estado no
    es 'disponible', la consulta entera falla y no se sirve ningún resultado parcial.
    """
    a, b = ent.db, ent.db_bi
    compuerta = (f"CROSS JOIN {a}.ctl_estado_capa e "
                 f"WHERE assert_true(e.estado = 'disponible', 'Capa analitica en publicacion o recuperacion') IS NULL")
    spark.sql(f"""
CREATE OR REPLACE VIEW {b}.v_citas AS
SELECT c.codigo                       AS clinica_codigo,
       c.nombre                       AS clinica,
       p.nombre                       AS profesional,
       p.especialidad                 AS especialidad_profesional,
       s.nombre                       AS servicio,
       s.especialidad                 AS especialidad_servicio,
       fa.fecha                       AS fecha_atencion,
       h.mes_atencion                 AS mes_atencion,
       fa.anio                        AS anio_atencion,
       fc.fecha                       AS fecha_creacion,
       h.estado                       AS estado,
       h.es_reprogramacion            AS es_reprogramacion,
       h.anticipacion_horas           AS anticipacion_horas,
       CASE WHEN h.estado = 'reservada'    THEN 1 ELSE 0 END AS n_reservada,
       CASE WHEN h.estado = 'atendida'     THEN 1 ELSE 0 END AS n_atendida,
       CASE WHEN h.estado = 'ausente'      THEN 1 ELSE 0 END AS n_ausente,
       CASE WHEN h.estado = 'cancelada'    THEN 1 ELSE 0 END AS n_cancelada,
       CASE WHEN h.estado = 'reprogramada' THEN 1 ELSE 0 END AS n_reprogramada,
       h.cita_id                      AS cita_id
  FROM {a}.hechos_cita h
  JOIN {a}.dim_clinica c     ON c.clinica_sk = h.clinica_sk
  JOIN {a}.dim_profesional p ON p.profesional_sk = h.profesional_sk
  JOIN {a}.dim_servicio s    ON s.servicio_sk = h.servicio_sk
  JOIN {a}.dim_fecha fa      ON fa.fecha_sk = h.fecha_atencion_sk
  JOIN {a}.dim_fecha fc      ON fc.fecha_sk = h.fecha_creacion_sk
  {compuerta}
""")
    spark.sql(f"""
CREATE OR REPLACE VIEW {b}.v_ultima_carga AS
SELECT c.codigo AS clinica_codigo,
       c.nombre AS clinica,
       e.ultima_carga_en AS ultima_carga_utc,
       from_utc_timestamp(e.ultima_carga_en, c.zona_horaria) AS ultima_carga_local,
       e.ultima_aplicacion_completa AS aplicacion_id
  FROM {a}.dim_clinica c
  {compuerta}
""")

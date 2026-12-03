"""Esquemas explícitos. Ningún job infiere tipos de los datos."""
from pyspark.sql.types import (
    BooleanType, DateType, DoubleType, IntegerType, LongType, StringType, StructField, StructType,
    TimestampType,
)


def _s(*campos):
    return StructType([StructField(n, t, True) for n, t in campos])


# ---- Lote crudo (lo que sale del OLTP). Todo nullable: la validación decide. ----
CRUDO_CITA = _s(
    ("cita_id", StringType()), ("clinica_id", StringType()), ("profesional_id", StringType()),
    ("servicio_id", StringType()), ("inicio", TimestampType()), ("fin", TimestampType()),
    ("estado", StringType()), ("cita_origen_id", StringType()), ("creada_en", TimestampType()),
    ("cerrada_en", TimestampType()), ("version", IntegerType()), ("cambio_seq", LongType()),
    ("actualizado_en", TimestampType()),
)
CRUDO_CLINICA = _s(
    ("clinica_id", StringType()), ("codigo", StringType()), ("nombre", StringType()),
    ("zona_horaria", StringType()), ("activa", BooleanType()),
)
CRUDO_PROFESIONAL = _s(
    ("profesional_id", StringType()), ("clinica_id", StringType()), ("nombre", StringType()),
    ("especialidad_id", StringType()), ("activo", BooleanType()), ("actualizado_en", TimestampType()),
)
CRUDO_SERVICIO = _s(
    ("servicio_id", StringType()), ("clinica_id", StringType()), ("nombre", StringType()),
    ("duracion_min", IntegerType()), ("especialidad_id", StringType()), ("activo", BooleanType()),
)
CRUDO_ESPECIALIDAD = _s(
    ("especialidad_id", StringType()), ("clinica_id", StringType()), ("nombre", StringType()),
)

CRUDOS = {
    "cita": CRUDO_CITA,
    "clinica": CRUDO_CLINICA,
    "profesional": CRUDO_PROFESIONAL,
    "servicio": CRUDO_SERVICIO,
    "especialidad": CRUDO_ESPECIALIDAD,
}

# Consultas de extracción (cuenta medicitas_etl). Los alias dejan las columnas
# con los nombres del esquema crudo.
CONSULTA_CITA = """
SELECT id::text AS cita_id, clinica_id::text, profesional_id::text, servicio_id::text,
       inicio, fin, estado::text, cita_origen_id::text, creada_en, cerrada_en,
       version, cambio_seq, actualizado_en
  FROM cita
 WHERE cambio_seq > {desde} AND cambio_seq <= {hasta}
"""
CONSULTAS_DIMENSION = {
    "clinica": "SELECT id::text AS clinica_id, codigo, nombre, zona_horaria, activa FROM clinica",
    "profesional": ("SELECT id::text AS profesional_id, clinica_id::text, nombre, especialidad_id::text, "
                    "activo, actualizado_en FROM profesional"),
    "servicio": ("SELECT id::text AS servicio_id, clinica_id::text, nombre, duracion_min, "
                 "especialidad_id::text, activo FROM servicio"),
    "especialidad": "SELECT id::text AS especialidad_id, clinica_id::text, nombre FROM especialidad",
}

# ---- Warehouse ----
HECHOS_CITA = StructType([
    StructField("cita_id", StringType(), False),
    StructField("clinica_sk", IntegerType(), False),
    StructField("profesional_sk", IntegerType(), False),
    StructField("servicio_sk", IntegerType(), False),
    StructField("fecha_creacion_sk", IntegerType(), False),
    StructField("fecha_atencion_sk", IntegerType(), False),
    StructField("estado", StringType(), False),
    StructField("es_reprogramacion", BooleanType(), False),
    StructField("cita_origen_id", StringType(), True),
    StructField("inicio_utc", TimestampType(), False),
    StructField("fin_utc", TimestampType(), False),
    StructField("inicio_local", TimestampType(), False),
    StructField("creada_en_utc", TimestampType(), False),
    StructField("cerrada_en_utc", TimestampType(), True),
    StructField("duracion_min", IntegerType(), False),
    StructField("anticipacion_horas", DoubleType(), False),
    StructField("version_aplicada", IntegerType(), False),
    StructField("cambio_seq", LongType(), True),
    StructField("lote_id", StringType(), False),
    StructField("aplicacion_id", StringType(), False),
    StructField("mes_atencion", StringType(), False),
])

DIM_CLINICA = StructType([
    StructField("clinica_sk", IntegerType(), False),
    StructField("clinica_id", StringType(), False),
    StructField("codigo", StringType(), False),
    StructField("nombre", StringType(), False),
    StructField("zona_horaria", StringType(), False),
    StructField("activa", BooleanType(), True),
])

DIM_SERVICIO = StructType([
    StructField("servicio_sk", IntegerType(), False),
    StructField("servicio_id", StringType(), False),
    StructField("clinica_id", StringType(), False),
    StructField("nombre", StringType(), False),
    StructField("duracion_min", IntegerType(), True),
    StructField("especialidad", StringType(), True),
    StructField("activo", BooleanType(), True),
])

DIM_PROFESIONAL = StructType([
    StructField("profesional_sk", IntegerType(), False),
    StructField("profesional_id", StringType(), False),
    StructField("clinica_id", StringType(), False),
    StructField("nombre", StringType(), False),
    StructField("especialidad_id", StringType(), True),
    StructField("especialidad", StringType(), True),
    StructField("activo", BooleanType(), True),
    StructField("vigente_desde", TimestampType(), False),
    StructField("vigente_hasta", TimestampType(), False),
    StructField("es_actual", BooleanType(), False),
    StructField("hash_atributos", StringType(), False),
])

DIM_FECHA = StructType([
    StructField("fecha_sk", IntegerType(), False),
    StructField("fecha", DateType(), False),
    StructField("anio", IntegerType(), False),
    StructField("trimestre", IntegerType(), False),
    StructField("mes", IntegerType(), False),
    StructField("mes_anio", StringType(), False),
    StructField("dia", IntegerType(), False),
    StructField("dia_semana", IntegerType(), False),
    StructField("nombre_dia", StringType(), False),
    StructField("es_fin_de_semana", BooleanType(), False),
])

CUARENTENA = StructType([
    StructField("lote_id", StringType(), True),
    StructField("cita_id", StringType(), True),
    StructField("tipo", StringType(), False),     # rechazo | descarte
    StructField("motivo", StringType(), False),
    StructField("version", IntegerType(), True),
    StructField("registro", StringType(), True),  # el registro original en JSON
    StructField("aplicacion_id", StringType(), False),
])

CTL_ESTADO_CAPA = StructType([
    StructField("estado", StringType(), False),          # disponible | publicando
    StructField("aplicacion_id", StringType(), True),
    StructField("cambiado_en", TimestampType(), False),
    StructField("ultima_carga_en", TimestampType(), True),
    StructField("ultima_aplicacion_completa", StringType(), True),
])

CTL_EJECUCION = StructType([
    StructField("modo", StringType(), False),
    StructField("lotes", StringType(), True),
    StructField("leidos", LongType(), True),
    StructField("validos", LongType(), True),
    StructField("rechazados", LongType(), True),
    StructField("descartados", LongType(), True),
    StructField("aplicados", LongType(), True),
    StructField("particiones", StringType(), True),
    StructField("inicio", TimestampType(), True),
    StructField("fin", TimestampType(), True),
    StructField("duracion_s", DoubleType(), True),
    StructField("estado", StringType(), False),
    StructField("aplicacion_id", StringType(), False),
])

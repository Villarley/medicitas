"""Dimensiones con claves sustitutas estables.

Las dimensiones son chicas: en cada aplicación se reconstruyen completas a partir
de la foto que trae el lote más reciente, pero cada clave de origen conserva la
clave sustituta que ya tenía. Solo las claves de origen nuevas reciben una clave
nueva (máximo actual + número de fila ordenado por la clave de origen).

dim_profesional es SCD tipo 2 sobre (nombre, especialidad_id):
 - una fila por versión, con vigente_desde, vigente_hasta (exclusivo) y es_actual;
 - un cambio cierra la versión actual en profesional.actualizado_en y abre otra;
 - la foto repetida no crea versiones (se compara el hash de atributos);
 - una foto con actualizado_en anterior a la versión vigente se ignora;
 - la primera versión arranca en 1900-01-01 para cubrir citas viejas.
"""
from __future__ import annotations

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

from . import esquemas

INICIO_TIEMPOS = "1900-01-01 00:00:00"
FIN_TIEMPOS = "9999-12-31 00:00:00"


def _max_sk(df: DataFrame, sk: str) -> int:
    return df.agg(F.max(sk)).first()[0] or 0


def _numerar(df: DataFrame, sk: str, base: int, orden: list[str]) -> DataFrame:
    w = Window.orderBy(*orden)
    return df.withColumn(sk, (F.row_number().over(w) + F.lit(base)).cast("int"))


def _scd1(existente: DataFrame, foto: DataFrame, id_col: str, sk: str, esquema) -> DataFrame:
    """Sobrescribe atributos y conserva la clave. Las claves de origen que ya no
    vienen en la foto se mantienen (en el OLTP no se borran)."""
    base = _max_sk(existente, sk)
    mapa = existente.select(id_col, sk)
    con = foto.join(mapa, id_col, "left")
    viejas = con.where(F.col(sk).isNotNull())
    nuevas = _numerar(con.where(F.col(sk).isNull()).drop(sk), sk, base, [id_col])
    ausentes = existente.join(foto.select(id_col), id_col, "left_anti")
    cols = [c.name for c in esquema.fields]
    return viejas.select(cols).unionByName(nuevas.select(cols)).unionByName(ausentes.select(cols))


def construir(spark: SparkSession, crudas: dict[str, DataFrame], existentes: dict[str, DataFrame]) -> tuple[dict, DataFrame]:
    """Devuelve las tres dimensiones nuevas y las filas de dimensión rechazadas."""
    rechazos = []

    clin = crudas["clinica"]
    malas = clin.where("clinica_id IS NULL OR codigo IS NULL OR nombre IS NULL OR zona_horaria IS NULL")
    rechazos.append(malas.select(F.lit("DIMENSION_INVALIDA:clinica").alias("motivo"),
                                 F.to_json(F.struct(*clin.columns)).alias("registro")))
    clin = clin.where("NOT (clinica_id IS NULL OR codigo IS NULL OR nombre IS NULL OR zona_horaria IS NULL)").dropDuplicates(["clinica_id"])
    dim_clinica = _scd1(existentes["dim_clinica"], clin, "clinica_id", "clinica_sk", esquemas.DIM_CLINICA)

    esp = crudas["especialidad"].select("especialidad_id", "clinica_id", F.col("nombre").alias("especialidad"))

    srv = crudas["servicio"]
    malas = srv.where("servicio_id IS NULL OR clinica_id IS NULL OR nombre IS NULL")
    rechazos.append(malas.select(F.lit("DIMENSION_INVALIDA:servicio").alias("motivo"),
                                 F.to_json(F.struct(*srv.columns)).alias("registro")))
    srv = (srv.where("NOT (servicio_id IS NULL OR clinica_id IS NULL OR nombre IS NULL)").dropDuplicates(["servicio_id"])
           .join(esp, ["especialidad_id", "clinica_id"], "left")
           .select("servicio_id", "clinica_id", "nombre", "duracion_min", "especialidad", "activo"))
    dim_servicio = _scd1(existentes["dim_servicio"], srv, "servicio_id", "servicio_sk", esquemas.DIM_SERVICIO)

    prof = crudas["profesional"]
    malas = prof.where("profesional_id IS NULL OR clinica_id IS NULL OR nombre IS NULL OR actualizado_en IS NULL")
    rechazos.append(malas.select(F.lit("DIMENSION_INVALIDA:profesional").alias("motivo"),
                                 F.to_json(F.struct(*prof.columns)).alias("registro")))
    prof = (prof.where("NOT (profesional_id IS NULL OR clinica_id IS NULL OR nombre IS NULL OR actualizado_en IS NULL)").dropDuplicates(["profesional_id"])
            .join(esp, ["especialidad_id", "clinica_id"], "left"))
    dim_profesional = _scd2_profesional(existentes["dim_profesional"], prof)

    rechazadas = rechazos[0].unionByName(rechazos[1]).unionByName(rechazos[2])
    return {"dim_clinica": dim_clinica, "dim_servicio": dim_servicio, "dim_profesional": dim_profesional}, rechazadas


def _scd2_profesional(existente: DataFrame, foto: DataFrame) -> DataFrame:
    cols = [c.name for c in esquemas.DIM_PROFESIONAL.fields]
    foto = foto.withColumn(
        "hash_atributos", F.sha2(F.concat_ws("|", "nombre", F.coalesce("especialidad_id", F.lit(""))), 256))

    actual = existente.where("es_actual")
    historia = existente.where("NOT es_actual")
    a = actual.alias("a")
    s = foto.alias("s")
    j = s.join(a, F.col("s.profesional_id") == F.col("a.profesional_id"), "left")

    # 1) Profesional nuevo: primera versión abierta desde 1900.
    nuevos = j.where(F.col("a.profesional_sk").isNull()).select(
        "s.profesional_id", "s.clinica_id", "s.nombre", "s.especialidad_id", "s.especialidad", "s.activo",
        F.to_timestamp(F.lit(INICIO_TIEMPOS)).alias("vigente_desde"),
        F.to_timestamp(F.lit(FIN_TIEMPOS)).alias("vigente_hasta"),
        F.lit(True).alias("es_actual"), "s.hash_atributos")

    # 2) Sin cambio en atributos versionados: se conserva la versión y se
    #    actualizan los atributos tipo 1 (nombre de la especialidad, activo).
    iguales = j.where(F.col("a.profesional_sk").isNotNull() & (F.col("a.hash_atributos") == F.col("s.hash_atributos"))).select(
        "a.profesional_sk", "a.profesional_id", "a.clinica_id", "a.nombre", "a.especialidad_id",
        F.col("s.especialidad").alias("especialidad"), F.col("s.activo").alias("activo"),
        "a.vigente_desde", "a.vigente_hasta", "a.es_actual", "a.hash_atributos")

    # 3) Cambio: se cierra la versión actual y se abre otra en actualizado_en.
    distinto = F.col("a.profesional_sk").isNotNull() & (F.col("a.hash_atributos") != F.col("s.hash_atributos"))
    # Una foto más vieja que la versión vigente no la reemplaza (lote repetido o atrasado).
    vieja = distinto & (F.col("s.actualizado_en") <= F.col("a.vigente_desde"))
    sin_cambio = j.where(vieja).select([F.col(f"a.{c}") for c in cols])
    cambio = j.where(distinto & ~vieja)
    corte = F.greatest(F.col("s.actualizado_en"), F.col("a.vigente_desde") + F.expr("INTERVAL 1 SECOND"))
    cerradas = cambio.select(
        "a.profesional_sk", "a.profesional_id", "a.clinica_id", "a.nombre", "a.especialidad_id", "a.especialidad",
        "a.activo", "a.vigente_desde", corte.alias("vigente_hasta"), F.lit(False).alias("es_actual"),
        "a.hash_atributos")
    abiertas = cambio.select(
        "s.profesional_id", "s.clinica_id", "s.nombre", "s.especialidad_id", "s.especialidad", "s.activo",
        corte.alias("vigente_desde"), F.to_timestamp(F.lit(FIN_TIEMPOS)).alias("vigente_hasta"),
        F.lit(True).alias("es_actual"), "s.hash_atributos")

    # 4) Profesionales que no vinieron en la foto: quedan como estaban.
    ausentes = actual.join(foto.select("profesional_id"), "profesional_id", "left_anti")

    base = _max_sk(existente, "profesional_sk")
    por_numerar = _numerar(nuevos.unionByName(abiertas), "profesional_sk", base, ["profesional_id", "vigente_desde"])

    return (historia.select(cols)
            .unionByName(ausentes.select(cols))
            .unionByName(iguales.select(cols))
            .unionByName(sin_cambio.select(cols))
            .unionByName(cerradas.select(cols))
            .unionByName(por_numerar.select(cols)))

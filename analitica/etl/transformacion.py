"""E2-4, E2-5 y la preparación de E2-8: de lotes crudos a particiones listas en staging.

Nada de lo que hace este módulo es visible para las consultas. Deja en
/staging/<aplicacion>/ las particiones completas de hechos que cambian, las
dimensiones nuevas y la cuarentena, más un manifiesto con los conteos que
espera ver la validación. La publicación es otro paso (publicacion.py).

Reglas de aplicación de una cita:
 - dentro de la corrida, de varias filas de la misma cita gana la versión mayor
   (desempate por cambio_seq); las demás se descartan con motivo;
 - contra el warehouse, la fila se aplica solo si su versión es mayor que la
   versión ya aplicada. Igual: ya estaba (repetición). Menor: llegó tarde y no
   puede revertir un estado más nuevo.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

from . import dimensiones, esquemas
from .archivos import ahora_iso, escribir_json, punto_de_falla
from .config import ESTADOS, Entorno
from .lotes import lotes_completos, pendientes, ruta_lote

UUID = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
MANIFIESTO_STAGING = "_staging.json"


def ruta_staging(ent: Entorno, aplicacion_id: str) -> Path:
    return ent.staging / aplicacion_id


def _leer_crudo(spark: SparkSession, lote_dir: Path, tabla: str) -> DataFrame:
    return spark.read.schema(esquemas.CRUDOS[tabla]).parquet(str(lote_dir / tabla))


def _cuarentena(df: DataFrame, tipo: str, motivo_col, aplicacion_id: str) -> DataFrame:
    crudas = [c.name for c in esquemas.CRUDO_CITA.fields]
    return df.select(
        F.col("lote_id"), F.col("cita_id"), F.lit(tipo).alias("tipo"),
        (motivo_col if not isinstance(motivo_col, str) else F.lit(motivo_col)).alias("motivo"),
        F.col("version"), F.to_json(F.struct(*crudas)).alias("registro"),
        F.lit(aplicacion_id).alias("aplicacion_id"))


def _motivo_invalido() -> F.Column:
    """Primera regla que falla, o NULL si el registro es válido."""
    return (
        F.when(F.col("cita_id").isNull() | ~F.col("cita_id").rlike(UUID), "CITA_ID_INVALIDO")
        .when(F.col("clinica_id").isNull() | F.col("profesional_id").isNull() | F.col("servicio_id").isNull(),
              "CAMPO_OBLIGATORIO_NULO")
        .when(F.col("inicio").isNull() | F.col("fin").isNull() | F.col("creada_en").isNull(), "FECHA_INVALIDA")
        .when(F.col("estado").isNull() | ~F.col("estado").isin(*ESTADOS), "ESTADO_INVALIDO")
        .when(F.col("fin") <= F.col("inicio"), "RANGO_INVALIDO")
        .when(F.col("version").isNull() | (F.col("version") < 1), "VERSION_INVALIDA")
        .when((F.col("estado") == "reservada") & F.col("cerrada_en").isNotNull(), "CIERRE_INCOHERENTE")
        .when(F.col("cita_origen_id").isNotNull() & ~F.col("cita_origen_id").rlike(UUID), "ORIGEN_INVALIDO")
    )


def _tabla_o_vacia(spark: SparkSession, ent: Entorno, nombre: str, esquema) -> DataFrame:
    df = spark.table(ent.tabla(nombre))
    return df.select([c.name for c in esquema.fields])


def preparar(spark: SparkSession, ent: Entorno, aplicacion_id: str, modo: str = "incremental",
             desde_mes: str | None = None, hasta_mes: str | None = None) -> dict | None:
    if modo == "reprocesar":
        if not (desde_mes and hasta_mes):
            raise ValueError("reprocesar necesita desde_mes y hasta_mes (AAAA-MM)")
        lotes = lotes_completos(ent)
    else:
        lotes = pendientes(ent)
    if not lotes:
        print("No hay lotes pendientes")
        return None

    destino = ruta_staging(ent, aplicacion_id)
    if destino.exists():
        shutil.rmtree(destino)  # resto de un intento anterior de esta misma aplicación
    destino.mkdir(parents=True)

    ids_lotes = [m["lote_id"] for m in lotes]
    citas = None
    for m in lotes:
        df = _leer_crudo(spark, ruta_lote(ent, m["lote_id"]), "cita").withColumn("lote_id", F.lit(m["lote_id"]))
        citas = df if citas is None else citas.unionByName(df)

    # ---- Dimensiones: foto del lote completo más reciente (aunque ya esté
    # aplicado), así repetir un lote viejo no trae una foto vieja. Claves estables.
    ultimo = ruta_lote(ent, lotes_completos(ent)[-1]["lote_id"])
    crudas = {t: _leer_crudo(spark, ultimo, t) for t in ("clinica", "profesional", "servicio", "especialidad")}
    existentes = {n: _tabla_o_vacia(spark, ent, n, s) for n, s in (
        ("dim_clinica", esquemas.DIM_CLINICA), ("dim_servicio", esquemas.DIM_SERVICIO),
        ("dim_profesional", esquemas.DIM_PROFESIONAL))}
    dims, dims_rechazadas = dimensiones.construir(spark, crudas, existentes)
    for nombre, df in dims.items():
        df.coalesce(1).write.parquet(str(destino / nombre))
    dims = {n: spark.read.parquet(str(destino / n)) for n in dims}  # cortar el linaje: se leen de staging

    # ---- Validación de campos ----
    citas = citas.withColumn("_motivo", _motivo_invalido()).persist()
    leidos = citas.count()
    invalidas = citas.where(F.col("_motivo").isNotNull())
    validas = citas.where(F.col("_motivo").isNull()).drop("_motivo")

    # ---- Integración con dimensiones (y referencias faltantes) ----
    clin = dims["dim_clinica"].select("clinica_id", "clinica_sk", "zona_horaria")
    srv = dims["dim_servicio"].select("servicio_id", F.col("clinica_id").alias("_srv_clinica"), "servicio_sk")
    prof = dims["dim_profesional"].select(
        F.col("profesional_id").alias("_p_id"), F.col("clinica_id").alias("_p_clinica"), "profesional_sk",
        "vigente_desde", "vigente_hasta")
    fechas = spark.table(ent.tabla("dim_fecha")).select("fecha_sk")

    con = (validas.join(clin, "clinica_id", "left")
           .join(srv, (validas.servicio_id == srv.servicio_id) & (validas.clinica_id == srv._srv_clinica), "left")
           .drop(srv.servicio_id).drop("_srv_clinica"))
    # SCD2: la versión del profesional vigente en el instante de negocio (creada_en).
    con = (con.join(prof, (con.profesional_id == prof._p_id) & (con.clinica_id == prof._p_clinica)
                    & (con.creada_en >= prof.vigente_desde) & (con.creada_en < prof.vigente_hasta), "left")
           .drop("_p_id", "_p_clinica", "vigente_desde", "vigente_hasta"))

    con = (con
           .withColumn("inicio_local", F.from_utc_timestamp("inicio", F.col("zona_horaria")))
           .withColumn("creada_local", F.from_utc_timestamp("creada_en", F.col("zona_horaria")))
           .withColumn("mes_atencion", F.date_format("inicio_local", "yyyy-MM"))
           .withColumn("fecha_atencion_sk", F.date_format("inicio_local", "yyyyMMdd").cast("int"))
           .withColumn("fecha_creacion_sk", F.date_format("creada_local", "yyyyMMdd").cast("int")))
    con = (con.join(fechas.withColumnRenamed("fecha_sk", "_fa"), con.fecha_atencion_sk == F.col("_fa"), "left")
           .join(fechas.withColumnRenamed("fecha_sk", "_fc"), con.fecha_creacion_sk == F.col("_fc"), "left"))
    con = con.withColumn(
        "_motivo",
        F.when(F.col("clinica_sk").isNull(), "REF_CLINICA_FALTANTE")
        .when(F.col("servicio_sk").isNull(), "REF_SERVICIO_FALTANTE")
        .when(F.col("profesional_sk").isNull(), "REF_PROFESIONAL_FALTANTE")
        .when(F.col("_fa").isNull() | F.col("_fc").isNull(), "REF_FECHA_FALTANTE")).drop("_fa", "_fc")
    sin_ref = con.where(F.col("_motivo").isNotNull())
    con = con.where(F.col("_motivo").isNull()).drop("_motivo")

    # ---- Deduplicación dentro de la corrida ----
    w = Window.partitionBy("cita_id").orderBy(F.col("version").desc(), F.col("cambio_seq").desc_nulls_last(),
                                              F.col("lote_id").desc())
    con = con.withColumn("_rn", F.row_number().over(w)).withColumn("_vmax", F.max("version").over(w.rowsBetween(
        Window.unboundedPreceding, Window.unboundedFollowing)))
    superadas = con.where("_rn > 1").withColumn(
        "_motivo", F.when(F.col("version") == F.col("_vmax"), "DUPLICADO").otherwise("VERSION_SUPERADA_EN_CORRIDA"))
    ganadoras = con.where("_rn = 1").drop("_rn", "_vmax")

    hechos_tabla = spark.table(ent.tabla("hechos_cita"))
    if modo == "reprocesar":
        en_rango = (F.col("mes_atencion") >= desde_mes) & (F.col("mes_atencion") <= hasta_mes)
        # Las citas que hoy están en el rango también entran, aunque su versión
        # nueva haya cambiado de mes: hay que sacarlas de su partición vieja.
        ids_en_rango = hechos_tabla.where(en_rango).select("cita_id")
        aplicar = ganadoras.where(en_rango).unionByName(
            ganadoras.join(ids_en_rango, "cita_id", "left_semi").where(~en_rango)).dropDuplicates(["cita_id"])
        repetidas = ganadoras.limit(0).withColumn("_motivo", F.lit(None).cast("string"))
        meses_rango = [r[0] for r in spark.sql(
            f"SELECT date_format(m, 'yyyy-MM') FROM (SELECT explode(sequence(to_date('{desde_mes}-01'), "
            f"to_date('{hasta_mes}-01'), interval 1 month)) AS m)").collect()]
    else:
        previas = hechos_tabla.select(F.col("cita_id").alias("_id"), F.col("version_aplicada").alias("_vap"),
                                      F.col("mes_atencion").alias("_mes_prev"))
        cmp = ganadoras.join(previas, ganadoras.cita_id == previas._id, "left")
        aplicar = cmp.where(F.col("_vap").isNull() | (F.col("version") > F.col("_vap"))).drop("_id", "_vap", "_mes_prev")
        repetidas = cmp.where(F.col("_vap").isNotNull() & (F.col("version") <= F.col("_vap"))).withColumn(
            "_motivo", F.when(F.col("version") == F.col("_vap"), "VERSION_YA_APLICADA").otherwise("VERSION_ANTIGUA"))
        meses_rango = []

    filas = aplicar.select(
        F.col("cita_id"), F.col("clinica_sk").cast("int"), F.col("profesional_sk").cast("int"),
        F.col("servicio_sk").cast("int"), F.col("fecha_creacion_sk"), F.col("fecha_atencion_sk"),
        F.col("estado"), F.col("cita_origen_id").isNotNull().alias("es_reprogramacion"), F.col("cita_origen_id"),
        F.col("inicio").alias("inicio_utc"), F.col("fin").alias("fin_utc"), F.col("inicio_local"),
        F.col("creada_en").alias("creada_en_utc"), F.col("cerrada_en").alias("cerrada_en_utc"),
        ((F.unix_timestamp("fin") - F.unix_timestamp("inicio")) / 60).cast("int").alias("duracion_min"),
        ((F.unix_timestamp("inicio") - F.unix_timestamp("creada_en")) / 3600.0).alias("anticipacion_horas"),
        F.col("version").alias("version_aplicada"), F.col("cambio_seq"), F.col("lote_id"),
        F.lit(aplicacion_id).alias("aplicacion_id"), F.col("mes_atencion"),
    ).persist()

    # ---- Particiones afectadas: donde caen ahora y donde estaban antes ----
    ids = filas.select("cita_id")
    antes = hechos_tabla.join(ids, "cita_id", "left_semi").select("mes_atencion").distinct()
    meses = sorted({r[0] for r in filas.select("mes_atencion").distinct().collect()}
                   | {r[0] for r in antes.collect()} | set(meses_rango))

    if meses:
        previas_part = hechos_tabla.where(F.col("mes_atencion").isin(meses))
        if modo == "reprocesar":
            # Reconstrucción desde la fuente: dentro del rango no se conserva nada
            # que no venga de los lotes; fuera del rango, solo se quita lo que se movió.
            conservar = previas_part.where(~F.col("mes_atencion").isin(meses_rango)).join(ids, "cita_id", "left_anti")
        else:
            conservar = previas_part.join(ids, "cita_id", "left_anti")
        nuevas = conservar.select([c.name for c in esquemas.HECHOS_CITA.fields]).unionByName(filas)
        (nuevas.repartition("mes_atencion").write.partitionBy("mes_atencion")
         .parquet(str(destino / "hechos_cita")))
        punto_de_falla("transformacion_parcial")
        escritas = spark.read.parquet(str(destino / "hechos_cita"))
        por_mes = {r["mes_atencion"]: r["n"] for r in escritas.groupBy("mes_atencion").agg(F.count("*").alias("n")).collect()}
    else:
        por_mes = {}
    particiones = {m: por_mes.get(m, 0) for m in meses}
    for m, n in particiones.items():
        if n == 0:  # partición que queda vacía: directorio vacío, se publica igual
            (destino / "hechos_cita" / f"mes_atencion={m}").mkdir(parents=True, exist_ok=True)

    # ---- Cuarentena: rechazos (inválidos) y descartes (duplicados, versiones viejas) ----
    q = (_cuarentena(invalidas, "rechazo", F.col("_motivo"), aplicacion_id)
         .unionByName(_cuarentena(sin_ref, "rechazo", F.col("_motivo"), aplicacion_id))
         .unionByName(_cuarentena(superadas, "descarte", F.col("_motivo"), aplicacion_id))
         .unionByName(_cuarentena(repetidas, "descarte", F.col("_motivo"), aplicacion_id))
         .unionByName(dims_rechazadas.select(
             F.lit(None).cast("string").alias("lote_id"), F.lit(None).cast("string").alias("cita_id"),
             F.lit("rechazo").alias("tipo"), "motivo", F.lit(None).cast("int").alias("version"), "registro",
             F.lit(aplicacion_id).alias("aplicacion_id"))))
    q.drop("aplicacion_id").coalesce(1).write.parquet(str(destino / "cuarentena"))
    cuarentena = spark.read.parquet(str(destino / "cuarentena"))
    por_motivo = {f"{r['tipo']}:{r['motivo']}": r["n"] for r in
                  cuarentena.groupBy("tipo", "motivo").agg(F.count("*").alias("n")).collect()}
    rechazados = sum(v for k, v in por_motivo.items() if k.startswith("rechazo:") and "DIMENSION" not in k)
    descartados = sum(v for k, v in por_motivo.items() if k.startswith("descarte:"))
    aplicados = filas.count()
    # En reprocesar, las citas fuera del rango pedido no se tocan (ni se descartan).
    fuera_de_rango = ganadoras.count() - aplicados if modo == "reprocesar" else 0

    manifiesto = {
        "aplicacion_id": aplicacion_id,
        "modo": modo,
        "rango": [desde_mes, hasta_mes] if modo == "reprocesar" else None,
        "lotes": ids_lotes,
        "particiones": particiones,
        "dimensiones": {n: spark.read.parquet(str(destino / n)).count() for n in dims},
        "metricas": {
            "leidos": leidos, "validos": leidos - rechazados, "rechazados": rechazados,
            "descartados": descartados, "aplicados": aplicados, "fuera_de_rango": fuera_de_rango,
            "por_motivo": por_motivo,
        },
        "creado_en": ahora_iso(),
    }
    # Conciliación de la corrida: todo lo leído quedó aplicado, rechazado o descartado.
    if leidos != rechazados + descartados + aplicados + fuera_de_rango:
        raise RuntimeError(f"Conciliación fallida: leidos={leidos} rechazados={rechazados} "
                           f"descartados={descartados} aplicados={aplicados}")
    escribir_json(destino / MANIFIESTO_STAGING, manifiesto)
    citas.unpersist()
    filas.unpersist()
    print(f"Staging {aplicacion_id}: {manifiesto['metricas']} particiones={particiones}")
    return manifiesto

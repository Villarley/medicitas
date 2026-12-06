"""Conjunto sintético para medir rendimiento.

Escribe un lote crudo con el mismo formato que la extracción y lo registra en
el entorno `rendimiento` (/data/pruebas/rendimiento, bases analitica_rendimiento
y bi_rendimiento). Después se carga con el ETL normal:

    python /opt/medicitas/rendimiento/generar.py --citas 2000000 --meses 36 --semilla 2026
    python -m etl.cli ciclo --entorno rendimiento

Las citas se generan con Spark a partir de spark.range y un hash del número de
fila con la semilla, así el resultado es el mismo sin importar cuántas
particiones o núcleos use Spark.
"""
from __future__ import annotations

import argparse
import random
import sys
from datetime import date

sys.path.insert(0, "/opt/medicitas")

from pyspark.sql import functions as F  # noqa: E402

from etl import esquemas  # noqa: E402
from etl.catalogo import inicializar  # noqa: E402
from etl.config import entorno  # noqa: E402
from etl.extraccion import registrar_lote_externo  # noqa: E402
from etl.spark import sesion  # noqa: E402

ZONAS = ["America/Costa_Rica", "America/Costa_Rica", "America/Bogota"]
ESPECIALIDADES = ["Medicina general", "Odontología", "Psicología", "Pediatría"]
SERVICIOS = [("Consulta general", 30, 0), ("Control", 30, 0), ("Limpieza dental", 45, 1),
             ("Sesión de terapia", 60, 2), ("Consulta pediátrica", 30, 3)]
NOMBRES = ["Ana", "Luis", "María", "Jorge", "Sofía", "Daniel", "Laura", "Carlos", "Valeria", "Andrés"]
APELLIDOS = ["Rojas", "Mora", "Vargas", "Jiménez", "Solano", "Castro", "Araya", "Quesada"]
CREADO = "2023-06-01 00:00:00"


def uuid_py(prefijo: str, *n: int) -> str:
    return f"{prefijo}{n[0]:06x}-0000-4000-8000-{(n[1] if len(n) > 1 else 0):012x}"


def uuid_col(prefijo: str, a, b=None):
    return F.format_string(f"{prefijo}%06x-0000-4000-8000-%012x", a, b if b is not None else F.lit(0))


def dimensiones(clinicas: int, profesionales: int, semilla: int) -> dict[str, list[tuple]]:
    rnd = random.Random(semilla)
    clin, esp, srv, prof = [], [], [], []
    for c in range(clinicas):
        cid = uuid_py("c2", c)
        clin.append((cid, f"rend-{c + 1:02d}", f"Clínica Rendimiento {c + 1}", ZONAS[c % len(ZONAS)], True))
        for e, nombre in enumerate(ESPECIALIDADES):
            esp.append((uuid_py("e2", c, e), cid, nombre))
        for s, (nombre, dur, e) in enumerate(SERVICIOS):
            srv.append((uuid_py("b2", c, s), cid, nombre, dur, uuid_py("e2", c, e), True))
        for p in range(profesionales):
            nombre = f"{rnd.choice(NOMBRES)} {rnd.choice(APELLIDOS)} {p + 1}"
            prof.append((uuid_py("d2", c, p), cid, nombre, uuid_py("e2", c, p % len(ESPECIALIDADES)), True,
                         None))
    return {"clinica": clin, "especialidad": esp, "servicio": srv, "profesional": prof}


def citas(spark, n: int, clinicas: int, profesionales: int, desde: date, meses: int, hoy: str, semilla: int):
    def u(k: int):
        # Uniforme en [0, 1) que depende solo del número de fila, la semilla y k.
        return (F.xxhash64(F.col("id"), F.lit(semilla), F.lit(k)).bitwiseAND(F.lit(0x7FFFFFFF)) / 2147483648.0)

    hasta = date(desde.year + (desde.month - 1 + meses) // 12, (desde.month - 1 + meses) % 12 + 1, 1)
    dias = (hasta - desde).days
    duraciones = F.array(*[F.lit(d) for _, d, _ in SERVICIOS])
    zonas = F.array(*[F.lit(z) for z in ZONAS])

    df = (spark.range(n)
          .withColumn("c", (u(1) * clinicas).cast("int"))
          .withColumn("p", (u(2) * profesionales).cast("int"))
          .withColumn("s", (u(3) * len(SERVICIOS)).cast("int"))
          .withColumn("zona", F.element_at(zonas, F.col("c") % len(ZONAS) + 1))
          .withColumn("dur", F.element_at(duraciones, F.col("s") + 1))
          .withColumn("inicio_local", F.to_timestamp(F.lit(desde.isoformat()))
                      + F.make_dt_interval((u(4) * dias).cast("int"), 8 + (u(5) * 10).cast("int"),
                                           (u(6) * 2).cast("int") * 30))
          .withColumn("inicio", F.to_utc_timestamp("inicio_local", F.col("zona")))
          .withColumn("fin", F.col("inicio") + F.make_dt_interval(F.lit(0), F.lit(0), F.col("dur")))
          .withColumn("creada_en", F.col("inicio") - F.make_dt_interval(F.lit(0), 1 + (u(7) * 720).cast("int")))
          .withColumn("r", u(8)))
    pasada = F.col("inicio") < F.to_timestamp(F.lit(hoy))
    df = df.withColumn(
        "estado",
        F.when(~pasada, F.when(F.col("r") < 0.08, "cancelada").otherwise("reservada"))
        .when(F.col("r") < 0.68, "atendida").when(F.col("r") < 0.78, "ausente")
        .when(F.col("r") < 0.92, "cancelada").when(F.col("r") < 0.98, "reprogramada").otherwise("reservada"))
    cierre_anticipado = F.col("creada_en") + (F.col("inicio") - F.col("creada_en")) * u(9)
    df = df.withColumn(
        "cerrada_en",
        F.when(F.col("estado").isin("atendida", "ausente"), F.col("fin"))
        .when(F.col("estado").isin("cancelada", "reprogramada"), cierre_anticipado))
    return df.select(
        uuid_col("a2", F.lit(semilla % 0xFFFFFF), F.col("id")).alias("cita_id"),
        uuid_col("c2", F.col("c")).alias("clinica_id"),
        uuid_col("d2", F.col("c"), F.col("p")).alias("profesional_id"),
        uuid_col("b2", F.col("c"), F.col("s")).alias("servicio_id"),
        "inicio", "fin", "estado",
        F.lit(None).cast("string").alias("cita_origen_id"),
        "creada_en", "cerrada_en",
        F.when(F.col("estado") == "reservada", 1).otherwise(2).alias("version"),
        (F.col("id") + 1).alias("cambio_seq"),
        F.coalesce("cerrada_en", "creada_en").alias("actualizado_en"),
    )


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--citas", type=int, default=2_000_000)
    p.add_argument("--meses", type=int, default=36)
    p.add_argument("--desde", default="2024-01-01")
    p.add_argument("--clinicas", type=int, default=6)
    p.add_argument("--profesionales", type=int, default=8, help="por clínica")
    p.add_argument("--hoy", default="2026-12-01", help="antes de esta fecha las citas ya tienen desenlace")
    p.add_argument("--semilla", type=int, default=2026)
    p.add_argument("--entorno", default="rendimiento")
    a = p.parse_args()

    spark = sesion("generar-rendimiento")
    ent = entorno(a.entorno)
    inicializar(spark, ent)

    tablas = {t: spark.createDataFrame(filas, esquemas.CRUDOS[t]) for t, filas in
              dimensiones(a.clinicas, a.profesionales, a.semilla).items()}
    # Fecha fija para el SCD2: todos los profesionales vigentes desde antes de la primera cita.
    tablas["profesional"] = tablas["profesional"].withColumn("actualizado_en", F.to_timestamp(F.lit(CREADO)))
    tablas["cita"] = citas(spark, a.citas, a.clinicas, a.profesionales, date.fromisoformat(a.desde), a.meses,
                           a.hoy, a.semilla)

    lote = f"REND_s{a.semilla}_n{a.citas}_m{a.meses}"
    m = registrar_lote_externo(spark, ent, lote, tablas, (0, a.citas))
    print(f"Lote {lote} en {ent.nombre}: {m['conteos']}")
    spark.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())

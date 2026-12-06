"""Experimento de optimización: indicador de ausentismo sin y con poda de particiones.

    python /opt/medicitas/rendimiento/medir.py --corridas 5

Una sola sesión de Spark con la misma configuración que los jobs del ETL. Antes
de medir corre cada variante --calentamiento veces y descarta esos tiempos (calentamiento de la
JVM, del cliente del metastore y del caché de archivos del sistema operativo).
Después alterna A y B, limpia el caché de Spark antes de cada corrida y toma el
tiempo de collect(), que incluye planificar, leer y agregar. De cada corrida
saca del plan ejecutado los archivos, particiones, bytes y filas que leyó el
escaneo de hechos_cita. Termina con error si A y B no devuelven lo mismo.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, "/opt/medicitas")

from etl.config import entorno  # noqa: E402
from etl.spark import sesion  # noqa: E402

DIR = Path(__file__).resolve().parent
VARIANTES = {"A": DIR / "consultas" / "a_sin_poda.sql", "B": DIR / "consultas" / "b_con_poda.sql"}


def sql(variante: str, db: str, clinica: str, desde: str, hasta: str) -> str:
    texto = VARIANTES[variante].read_text(encoding="utf-8")
    texto = "\n".join(l for l in texto.splitlines() if not l.strip().startswith("--"))
    return texto.replace("${db}", db).replace("${clinica}", clinica).replace("${desde}", desde).replace(
        "${hasta}", hasta)


def escaneos(plan) -> list[dict]:
    nombre = plan.getClass().getSimpleName()
    if nombre == "AdaptiveSparkPlanExec":
        return escaneos(plan.executedPlan())
    if nombre.endswith("QueryStageExec"):
        return escaneos(plan.plan())
    if nombre == "ReusedExchangeExec":
        return escaneos(plan.child())
    salida = []
    if nombre == "FileSourceScanExec":
        m = plan.metrics()

        def valor(k):
            return int(m.apply(k).value()) if m.contains(k) else None

        salida.append({"tabla": plan.nodeName().split(" ")[-1], "archivos": valor("numFiles"),
                       "particiones": valor("numPartitions"), "bytes": valor("filesSize"),
                       "filas": valor("numOutputRows")})
    hijos = plan.children()
    for i in range(hijos.size()):
        salida.extend(escaneos(hijos.apply(i)))
    return salida


def correr(spark, variante: str, consulta: str) -> tuple[float, list, dict]:
    spark.catalog.clearCache()
    df = spark.sql(consulta)
    t0 = time.perf_counter()
    filas = df.collect()
    segundos = time.perf_counter() - t0
    hechos = [e for e in escaneos(df._jdf.queryExecution().executedPlan()) if e["tabla"].endswith(".hechos_cita")]
    return segundos, [tuple(r) for r in filas], hechos[0] if hechos else {}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--entorno", default="rendimiento")
    p.add_argument("--clinica", default="rend-01")
    p.add_argument("--desde", default="2025-06-01")
    p.add_argument("--hasta", default="2025-06-30")
    p.add_argument("--corridas", type=int, default=10)
    p.add_argument("--calentamiento", type=int, default=3)
    p.add_argument("--salida", default=str(DIR / "resultados"))
    a = p.parse_args()

    ent = entorno(a.entorno)
    salida = Path(a.salida)
    salida.mkdir(parents=True, exist_ok=True)
    spark = sesion("medir")
    consultas = {v: sql(v, ent.db, a.clinica, a.desde, a.hasta) for v in VARIANTES}

    for v, q in consultas.items():
        (salida / f"plan_{v}.txt").write_text(
            spark.sql(f"EXPLAIN FORMATTED {q}").first()[0], encoding="utf-8")

    resultados = {}
    for i in range(a.calentamiento):
        for v, q in consultas.items():
            s, filas, _ = correr(spark, v, q)
            resultados[v] = filas
            print(f"calentamiento {i + 1} {v}: {s:.3f} s")
    if sorted(resultados["A"]) != sorted(resultados["B"]):
        print("A y B devuelven resultados distintos: la variante B no es válida", file=sys.stderr)
        return 1

    corridas = []
    for i in range(1, a.corridas + 1):
        for v in ("A", "B") if i % 2 else ("B", "A"):
            s, filas, esc = correr(spark, v, consultas[v])
            if sorted(filas) != sorted(resultados["A"]):
                print(f"Corrida {i} de {v} cambió el resultado", file=sys.stderr)
                return 1
            corridas.append({"variante": v, "corrida": i, "segundos": round(s, 4), **{
                k: esc.get(k) for k in ("archivos", "particiones", "bytes", "filas")}})
            print(f"{v} corrida {i}: {s:.3f} s  {esc}")

    with open(salida / "corridas.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(corridas[0]))
        w.writeheader()
        w.writerows(corridas)

    total = [r for r in resultados["A"] if r[0] == "total"]
    resumen = {
        "entorno": ent.nombre, "clinica": a.clinica, "periodo": [a.desde, a.hasta], "corridas": a.corridas, "calentamiento": a.calentamiento,
        "spark": spark.version, "master": spark.conf.get("spark.master"),
        "memoria_driver": spark.conf.get("spark.driver.memory"),
        "nucleos_visibles": os.cpu_count(), "plataforma": platform.platform(),
        "filas_hechos": spark.table(ent.tabla("hechos_cita")).count(),
        "particiones_hechos": spark.sql(f"SHOW PARTITIONS {ent.tabla('hechos_cita')}").count(),
        "resultado_total": [str(x) for x in total[0]] if total else None,
        "mismo_resultado": True,
        "variantes": {},
    }
    for v in ("A", "B"):
        t = [c["segundos"] for c in corridas if c["variante"] == v]
        ultima = [c for c in corridas if c["variante"] == v][-1]
        resumen["variantes"][v] = {
            "tiempos": t, "mediana": round(statistics.median(t), 4), "media": round(statistics.mean(t), 4),
            "desviacion": round(statistics.stdev(t), 4) if len(t) > 1 else 0.0,
            "min": min(t), "max": max(t),
            **{k: ultima[k] for k in ("archivos", "particiones", "bytes", "filas")},
        }
    resumen["mejora_mediana"] = round(resumen["variantes"]["A"]["mediana"] / resumen["variantes"]["B"]["mediana"], 2)
    (salida / "resumen.json").write_text(json.dumps(resumen, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(resumen["variantes"], indent=2))
    spark.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())

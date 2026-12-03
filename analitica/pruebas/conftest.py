"""Utilidades comunes de las pruebas de la Etapa 2.

Las pruebas corren dentro del contenedor airflow-scheduler (tiene Spark,
PyHive, psycopg y acceso a la red de Compose):

    docker compose exec airflow-scheduler pytest -v /opt/medicitas/pruebas

Cada prueba que necesita un warehouse propio usa un entorno aparte
(/data/pruebas/<nombre>, bases analitica_<nombre> y bi_<nombre>) para no
tocar los datos de producción.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, "/opt/medicitas")

from etl.config import entorno  # noqa: E402
from etl.verificacion import consultar  # noqa: E402

RAIZ = Path("/opt/medicitas")
SQL_INDICADORES = RAIZ / "sql" / "indicadores"


def cli(*args, falla: str | None = None, esperar_codigo: int | None = 0) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("MEDICITAS_FALLA", None)
    if falla:
        env["MEDICITAS_FALLA"] = falla
    r = subprocess.run([sys.executable, "-m", "etl.cli", *args], cwd=RAIZ, env=env, capture_output=True, text=True,
                       timeout=900)
    if esperar_codigo is not None and r.returncode != esperar_codigo:
        raise AssertionError(f"etl {' '.join(args)} salió con {r.returncode}\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
    return r


def reiniciar_entorno(nombre: str):
    """Deja un entorno de prueba vacío: catálogo y archivos."""
    ent = entorno(nombre)
    if ent.raiz.exists():
        shutil.rmtree(ent.raiz)
    for base in (ent.db_bi, ent.db):
        consultar(f"DROP DATABASE IF EXISTS {base} CASCADE")
    cli("inicializar", "--entorno", nombre)
    return ent


def indicador(archivo: str, db: str, clinica: str, desde: str, hasta: str) -> list[dict]:
    sql = (SQL_INDICADORES / archivo).read_text(encoding="utf-8")
    sql = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
    sql = sql.replace("${db}", db).replace("${clinica}", clinica).replace("${desde}", desde).replace("${hasta}", hasta)
    from contextlib import closing
    from etl.verificacion import conectar
    with closing(conectar()) as conn, closing(conn.cursor()) as cur:
        cur.execute(sql)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, fila)) for fila in cur.fetchall()]


def total(filas: list[dict]) -> dict | None:
    return next((f for f in filas if f["nivel"] == "total"), None)


def cerca(a, b, tol=1e-5) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) < tol


@pytest.fixture(scope="session")
def esperado() -> dict:
    return json.loads((RAIZ / "datos" / "control" / "esperado.json").read_text(encoding="utf-8"))

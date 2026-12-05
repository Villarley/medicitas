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


# ---------------- API de la Etapa 1, Airflow y Superset ----------------
import time as _time  # noqa: E402

import requests  # noqa: E402

API = os.environ.get("API_URL_INTERNA", "http://api:8000") + "/api/v1"
KEYCLOAK = os.environ.get("KEYCLOAK_URL_INTERNA", "http://keycloak:8080")
AIRFLOW = "http://airflow-webserver:8080/api/v1"
SUPERSET = os.environ.get("SUPERSET_URL", "http://superset:8088")


def token_api(usuario: str) -> str:
    r = requests.post(f"{KEYCLOAK}/realms/medicitas/protocol/openid-connect/token", data={
        "grant_type": "password", "client_id": os.environ.get("KEYCLOAK_CLI_CLIENT_ID", "medicitas-cli"),
        "username": usuario, "password": os.environ["CLAVE_USUARIOS_PRUEBA"]}, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def api(metodo: str, ruta: str, token: str, **kw) -> requests.Response:
    return requests.request(metodo, f"{API}{ruta}", headers={"Authorization": f"Bearer {token}"}, timeout=30, **kw)


def correr_dag(conf: dict | None = None, timeout: int = 900) -> dict:
    """Dispara medicitas_etl por la API de Airflow y espera a que termine."""
    auth = (os.environ["AIRFLOW_ADMIN_USER"], os.environ["AIRFLOW_ADMIN_PASSWORD"])
    requests.patch(f"{AIRFLOW}/dags/medicitas_etl", json={"is_paused": False}, auth=auth, timeout=30).raise_for_status()
    # Si el scheduler ya lanzó una corrida programada, se espera a que termine (max_active_runs=1).
    r = requests.post(f"{AIRFLOW}/dags/medicitas_etl/dagRuns", json={"conf": conf or {}}, auth=auth, timeout=30)
    r.raise_for_status()
    run_id = r.json()["dag_run_id"]
    fin = _time.time() + timeout
    while _time.time() < fin:
        run = requests.get(f"{AIRFLOW}/dags/medicitas_etl/dagRuns/{run_id}", auth=auth, timeout=30).json()
        if run["state"] in ("success", "failed"):
            tareas = requests.get(f"{AIRFLOW}/dags/medicitas_etl/dagRuns/{run_id}/taskInstances", auth=auth,
                                  timeout=30).json()["task_instances"]
            run["tareas"] = {t["task_id"]: t["state"] for t in tareas}
            return run
        _time.sleep(5)
    raise TimeoutError(f"El DAG {run_id} no terminó en {timeout}s")


def token_superset(usuario: str, clave: str) -> str:
    r = requests.post(f"{SUPERSET}/api/v1/security/login",
                      json={"username": usuario, "password": clave, "provider": "db", "refresh": False}, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def superset(metodo: str, ruta: str, token: str, **kw) -> requests.Response:
    return requests.request(metodo, f"{SUPERSET}{ruta}", headers={"Authorization": f"Bearer {token}"}, timeout=120, **kw)


def dataset_id(token: str, nombre: str) -> int:
    q = f"(filters:!((col:table_name,opr:eq,value:{nombre})))"
    r = superset("GET", f"/api/v1/dataset/?q={q}", token)
    r.raise_for_status()
    return r.json()["result"][0]["id"]


def datos_grafico(token: str, ds: int, metricas, columnas, filtros=None, extras=None) -> requests.Response:
    consulta = {"metrics": metricas, "columns": columnas, "filters": filtros or [], "row_limit": 10000}
    if extras:
        consulta["extras"] = extras
    return superset("POST", "/api/v1/chart/data", token, json={
        "datasource": {"id": ds, "type": "table"}, "queries": [consulta],
        "result_format": "json", "result_type": "full"})


def clave_admin_superset():
    return os.environ["SUPERSET_ADMIN_USER"], os.environ["SUPERSET_ADMIN_PASSWORD"]


class SesionWeb:
    """Sesión de navegador contra Superset (cookie + token CSRF del formulario de login).

    Es lo que tendría un usuario real o un atacante con su cuenta: sirve para
    probar que las escrituras fallan por permisos y no por falta de CSRF."""

    def __init__(self, usuario: str, clave: str):
        import re
        self.s = requests.Session()
        html = self.s.get(f"{SUPERSET}/login/", timeout=30).text
        self.csrf = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
        r = self.s.post(f"{SUPERSET}/login/", data={"username": usuario, "password": clave, "csrf_token": self.csrf},
                        timeout=30, allow_redirects=True)
        r.raise_for_status()

    def __call__(self, metodo: str, ruta: str, **kw) -> requests.Response:
        h = {"X-CSRFToken": self.csrf, "Referer": f"{SUPERSET}/"}
        return self.s.request(metodo, f"{SUPERSET}{ruta}", headers=h, timeout=120, **kw)

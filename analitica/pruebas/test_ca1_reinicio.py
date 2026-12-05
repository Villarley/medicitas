"""CA1: después de reiniciar Spark Thrift Server, Hive Metastore y Superset,
una sesión nueva consulta las tablas registradas sin reconstruir nada.

Se corre con analitica/pruebas/ca1_reinicio.sh (desde la máquina anfitriona):
fase 'antes' guarda conteos, se reinician los servicios, fase 'despues' compara.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from conftest import clave_admin_superset, consultar, dataset_id, datos_grafico, superset, token_superset

FOTO = Path(os.environ.get("DATA_ROOT", "/data")) / "control" / "ca1_antes.json"
TABLAS = ["hechos_cita", "dim_clinica", "dim_profesional", "dim_servicio", "dim_fecha", "cuarentena",
          "ctl_estado_capa", "ctl_ejecucion"]


def foto() -> dict:
    conteos = {t: consultar(f"SELECT count(*) FROM analitica.{t}")[0][0] for t in TABLAS}
    conteos["bi.v_citas"] = consultar("SELECT count(*) FROM bi.v_citas")[0][0]
    return conteos


@pytest.mark.skipif(os.environ.get("CA1_FASE") != "antes", reason="solo en la fase antes")
def test_antes():
    FOTO.write_text(json.dumps(foto()))


@pytest.mark.skipif(os.environ.get("CA1_FASE") != "despues", reason="solo en la fase despues")
def test_despues():
    tablas = {r[1] for r in consultar("SHOW TABLES IN analitica")}
    assert set(TABLAS) <= tablas
    antes = json.loads(FOTO.read_text())
    assert foto() == antes
    assert antes["hechos_cita"] > 0
    tok = token_superset(*clave_admin_superset())
    r = superset("GET", "/api/v1/dashboard/medicitas-indicadores/charts", tok)
    assert r.status_code == 200 and len(r.json()["result"]) >= 5
    r = datos_grafico(tok, dataset_id(tok, "v_citas"), ["citas"], [])
    assert r.status_code == 200
    assert r.json()["result"][0]["data"][0]["citas"] == antes["hechos_cita"]

"""CA7 y E2-10: aislamiento por clínica en Superset con cuentas restringidas.

Preparación: pila completa con datos cargados; cuentas admin.<clinica> que crea
init_superset.py (rol clinica_<codigo> + regla RLS).
Resultado esperado: cada cuenta ve solo su clínica en gráficos y datasets,
aunque manipule filtros o la cláusula WHERE, y no puede usar SQL Lab, ver la
conexión, editar datasets ni leer las reglas RLS. La caché no cruza clínicas.
"""
from __future__ import annotations

import os

import pytest

from conftest import SesionWeb, clave_admin_superset, dataset_id, datos_grafico, superset, token_superset

CLINICAS = ["central-cartago", "san-pedro", "bella-vista"]


@pytest.fixture(scope="module")
def ctx():
    adm = token_superset(*clave_admin_superset())
    clave = os.environ["SUPERSET_CLAVE_CLINICAS"]
    return {
        "admin": adm,
        "clinicas": {c: token_superset(f"admin.{c}", clave) for c in CLINICAS},
        "ds": dataset_id(adm, "v_citas"),
        "ds_carga": dataset_id(adm, "v_ultima_carga"),
    }


def filas(r):
    assert r.status_code == 200, r.text
    return r.json()["result"][0]["data"]


def test_cada_clinica_ve_solo_lo_suyo(ctx):
    todas = {f["clinica_codigo"]: f["citas"] for f in filas(datos_grafico(ctx["admin"], ctx["ds"], ["citas"], ["clinica_codigo"]))}
    assert set(todas) == set(CLINICAS)
    for c, tok in ctx["clinicas"].items():
        propias = filas(datos_grafico(tok, ctx["ds"], ["citas"], ["clinica_codigo"]))
        assert propias == [{"clinica_codigo": c, "citas": todas[c]}]
        carga = filas(datos_grafico(tok, ctx["ds_carga"], [], ["clinica_codigo"]))
        assert {f["clinica_codigo"] for f in carga} == {c}


def test_filtro_manipulado_no_revela_otra_clinica(ctx):
    tok = ctx["clinicas"]["san-pedro"]
    r = datos_grafico(tok, ctx["ds"], ["citas"], ["clinica_codigo"],
                      filtros=[{"col": "clinica_codigo", "op": "IN", "val": ["central-cartago", "bella-vista"]}])
    assert filas(r) == []
    r = datos_grafico(tok, ctx["ds"], ["citas"], ["clinica_codigo"],
                      extras={"where": "clinica_codigo = 'central-cartago' OR 1 = 1"})
    assert {f["clinica_codigo"] for f in filas(r)} <= {"san-pedro"}


def test_la_cache_no_cruza_clinicas(ctx):
    # Misma consulta, primero el admin (llena la caché con todas), después una clínica.
    q = (["citas", "tasa_ausentismo"], ["clinica_codigo", "mes_atencion"])
    filas(datos_grafico(ctx["admin"], ctx["ds"], *q))
    for c, tok in ctx["clinicas"].items():
        r = datos_grafico(tok, ctx["ds"], *q)
        assert {f["clinica_codigo"] for f in filas(r)} == {c}


def test_muestras_del_dataset_respetan_rls(ctx):
    web = SesionWeb("admin.bella-vista", os.environ["SUPERSET_CLAVE_CLINICAS"])
    r = web("POST", f"/datasource/samples?datasource_id={ctx['ds']}&datasource_type=table&force=true", json={})
    if r.status_code == 200:
        datos = r.json()["result"]["data"]
        assert {f["clinica_codigo"] for f in datos} <= {"bella-vista"}
    else:
        assert r.status_code == 403


def test_cuenta_de_clinica_sin_permisos_administrativos(ctx):
    web = SesionWeb("admin.central-cartago", os.environ["SUPERSET_CLAVE_CLINICAS"])
    assert web("GET", "/api/v1/me/").status_code == 200   # la sesión es válida
    prohibidos = [
        ("GET", "/api/v1/database/", None),                               # conexiones
        ("GET", "/api/v1/rowlevelsecurity/", None),                       # reglas RLS
        ("PUT", f"/api/v1/dataset/{ctx['ds']}", {"description": "x"}),    # editar dataset
        ("POST", "/api/v1/dataset/", {"database": 1, "schema": "analitica", "table_name": "hechos_cita"}),
        ("POST", "/api/v1/sqllab/execute/", {"database_id": 1, "sql": "SELECT * FROM analitica.hechos_cita"}),
        ("GET", "/api/v1/sqllab/", None),
        ("POST", "/api/v1/chart/", {"slice_name": "x", "viz_type": "table", "datasource_id": ctx["ds"],
                                    "datasource_type": "table"}),
    ]
    for metodo, ruta, cuerpo in prohibidos:
        r = web(metodo, ruta, json=cuerpo) if cuerpo is not None else web(metodo, ruta)
        assert "csrf" not in r.text.lower(), "debe fallar por permisos, no por CSRF"
        assert r.status_code == 403, \
            f"{metodo} {ruta} -> {r.status_code} {r.text[:200]}"
        assert "hechos_cita" not in r.text or r.status_code != 200


def test_dashboard_visible_y_graficos_con_datos_propios(ctx):
    tok = ctx["clinicas"]["san-pedro"]
    r = superset("GET", "/api/v1/dashboard/medicitas-indicadores", tok)
    assert r.status_code == 200
    r = superset("GET", "/api/v1/dashboard/medicitas-indicadores/charts", tok)
    assert r.status_code == 200
    assert len(r.json()["result"]) >= 5

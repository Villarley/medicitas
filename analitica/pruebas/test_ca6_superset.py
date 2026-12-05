"""CA6 (parte Superset) y E2-9: las métricas del dashboard coinciden con las
consultas Spark SQL de sql/indicadores sobre el warehouse de producción.

Son dos implementaciones independientes de las mismas fórmulas (métricas
guardadas en el dataset de Superset y archivos .sql). Los valores esperados
"a mano" se verifican en test_control.py; acá se verifica que Superset muestre
lo mismo que Spark SQL, por clínica y mes, incluido un periodo vacío.
"""
from __future__ import annotations

import calendar

import pytest

from conftest import cerca, clave_admin_superset, consultar, dataset_id, datos_grafico, indicador, token_superset, total

ESTADOS = ["reservada", "atendida", "ausente", "cancelada", "reprogramada"]


@pytest.fixture(scope="module")
def ctx():
    adm = token_superset(*clave_admin_superset())
    return {"tok": adm, "ds": dataset_id(adm, "v_citas")}


def casos():
    meses = [r[0] for r in consultar("SELECT DISTINCT mes_atencion FROM analitica.hechos_cita ORDER BY 1")]
    clinicas = [r[0] for r in consultar("SELECT codigo FROM analitica.dim_clinica ORDER BY 1")]
    return [(c, m) for c in clinicas for m in meses[:3]] + [(clinicas[0], "2020-01")]


def test_metricas_superset_igual_a_spark_sql(ctx):
    for clinica, mes in casos():
        anio, m = map(int, mes.split("-"))
        desde, hasta = f"{mes}-01", f"{mes}-{calendar.monthrange(anio, m)[1]:02d}"
        filtros = [{"col": "clinica_codigo", "op": "==", "val": clinica},
                   {"col": "mes_atencion", "op": "==", "val": mes}]
        r = datos_grafico(ctx["tok"], ctx["ds"],
                          ["tasa_ausentismo", "tasa_cancelacion", "anticipacion_promedio_horas", "reservadas",
                           "atendidas", "ausentes", "canceladas", "reprogramadas"], [], filtros)
        assert r.status_code == 200, r.text
        sup = r.json()["result"][0]["data"]
        sup = sup[0] if sup else {}
        args = ("analitica", clinica, desde, hasta)
        b = total(indicador("b_tasa_ausentismo.sql", *args))
        c = total(indicador("c_tasa_cancelacion.sql", *args))
        d = total(indicador("d_anticipacion_promedio.sql", *args))
        assert cerca(sup.get("tasa_ausentismo"), b and b["tasa_ausentismo"]), (clinica, mes, sup, b)
        assert cerca(sup.get("tasa_cancelacion"), c and c["tasa_cancelacion"]), (clinica, mes, sup, c)
        assert cerca(sup.get("anticipacion_promedio_horas"), d and d["anticipacion_promedio_horas"], 1e-3), (clinica, mes)
        a = {f["estado"]: f["citas"] for f in indicador("a_citas_por_estado.sql", *args) if f["nivel"] == "total"}
        for e in ESTADOS:
            assert (sup.get(f"{e}s") or 0) == a.get(e, 0), (clinica, mes, e)
        if mes == "2020-01":   # periodo sin citas: sin datos, nunca 0
            assert sup.get("tasa_ausentismo") is None and b is None

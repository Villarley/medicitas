"""Conjunto de control: CA3, CA5, CA6 (Spark SQL) y SCD2.

Requisitos: E2-4, E2-5, E2-7, E2-8, E2-9 y el módulo SCD2.
Preparación: entorno 'control' vacío; se cargan los lotes CTRL_01..03 de
datos/control y se aplica cada uno con el ciclo completo.
Resultado esperado: datos/control/esperado.json, calculado a mano.
"""
from __future__ import annotations

import json

import pytest

from conftest import cerca, cli, consultar, indicador, reiniciar_entorno, total

ENT = "control"
DB = "analitica_control"


def cid(n: int) -> str:
    return f"d1000000-0000-4000-8000-{n:012d}"


def hechos() -> dict:
    filas = consultar(f"SELECT cita_id, estado, mes_atencion, version_aplicada, cita_origen_id, clinica_sk, "
                      f"profesional_sk, servicio_sk, fecha_creacion_sk, fecha_atencion_sk, anticipacion_horas, "
                      f"inicio_utc, creada_en_utc FROM {DB}.hechos_cita")
    return {f[0]: f[1:] for f in filas}


def aplicar_lote(lote: str) -> None:
    cli("cargar-control", "--entorno", ENT, "--lotes", lote)
    cli("ciclo", "--entorno", ENT)


@pytest.fixture(scope="module")
def cargado():
    reiniciar_entorno(ENT)
    for lote in ("CTRL_01", "CTRL_02", "CTRL_03"):
        aplicar_lote(lote)
    return hechos()


def test_hechos_finales(cargado, esperado):
    """E2-7/E2-8: una fila por cita con su último estado y su versión."""
    esp = esperado["hechos"]
    assert len(cargado) == esp["total"]
    for n, e in esp["por_cita"].items():
        estado, mes, version, origen = cargado[cid(int(n))][:4]
        assert (estado, mes, version) == (e["estado"], e["mes"], e["version"]), n
        if "origen" in e:
            assert origen == cid(int(e["origen"]))


def test_cuarentena_y_orden(cargado, esperado):
    """CA5: inválidos con motivo; la versión atrasada de la cita 9 no la revierte."""
    filas = consultar(f"SELECT c.tipo, c.motivo, c.lote_id, count(*) FROM {DB}.cuarentena c "
                      f"WHERE c.cita_id IS NOT NULL OR c.motivo NOT LIKE 'DIMENSION%' "
                      f"GROUP BY c.tipo, c.motivo, c.lote_id")
    por_lote: dict = {}
    for tipo, motivo, lote, n in filas:
        por_lote.setdefault(lote, {})[f"{tipo}:{motivo}"] = n
    for lote, motivos in esperado["cuarentena"].items():
        assert por_lote.get(lote, {}) == motivos, lote
    assert cargado[cid(9)][0] == "atendida"
    assert cargado[cid(9)][2] == 2


def test_indicadores_spark_sql(cargado, esperado):
    """CA6: los cuatro indicadores contra los valores calculados a mano,
    incluidos un periodo vacío y denominadores nulos."""
    for caso in esperado["indicadores"]:
        args = (DB, caso["clinica"], caso["desde"], caso["hasta"])
        estados = {e: 0 for e in caso["estados"]}
        for f in indicador("a_citas_por_estado.sql", *args):
            if f["nivel"] == "total":
                estados[f["estado"]] = f["citas"]
        assert estados == caso["estados"], caso
        b = total(indicador("b_tasa_ausentismo.sql", *args))
        c = total(indicador("c_tasa_cancelacion.sql", *args))
        d = total(indicador("d_anticipacion_promedio.sql", *args))
        # Sin filas en el periodo no hay fila total: es "sin datos", igual que NULL.
        assert cerca(b and b["tasa_ausentismo"], caso["ausentismo"]), (caso, b)
        assert cerca(c and c["tasa_cancelacion"], caso["cancelacion"]), (caso, c)
        assert cerca(d and d["anticipacion_promedio_horas"], caso["anticipacion_horas"]), (caso, d)


def test_desglose_por_profesional(cargado, esperado):
    e = esperado["desglose_profesional"]
    args = (DB, e["clinica"], e["desde"], e["hasta"])
    filas = [f for f in indicador("b_tasa_ausentismo.sql", *args) if f["nivel"] == "profesional"]
    assert {f["grupo"] for f in filas} == set(e["filas"])
    for f in filas:
        assert cerca(f["tasa_ausentismo"], e["filas"][f["grupo"]]["ausentismo"]), f


def test_scd2_asociacion_historica(cargado, esperado):
    """Módulo SCD2: dos versiones de la Dra. Ana Uno sin solape; cada cita queda
    con la especialidad vigente cuando se creó."""
    p1 = "a1000000-0000-4000-8000-000000000001"
    versiones = consultar(f"SELECT profesional_sk, especialidad, vigente_desde, vigente_hasta, es_actual "
                          f"FROM {DB}.dim_profesional WHERE profesional_id = '{p1}' ORDER BY vigente_desde")
    assert len(versiones) == esperado["scd2"]["versiones_profesional_uno"]
    assert versiones[0][3] == versiones[1][2]          # cierra exactamente donde abre la siguiente
    assert [v[4] for v in versiones] == [False, True]
    esp = dict(consultar(f"SELECT h.cita_id, p.especialidad FROM {DB}.hechos_cita h "
                         f"JOIN {DB}.dim_profesional p ON p.profesional_sk = h.profesional_sk"))
    for n, especialidad in esperado["scd2"]["especialidad_por_cita"].items():
        assert esp[cid(int(n))] == especialidad, n


def _foto():
    return sorted(consultar(
        f"SELECT cita_id, estado, mes_atencion, version_aplicada, clinica_sk, profesional_sk, servicio_sk, "
        f"fecha_creacion_sk, fecha_atencion_sk, anticipacion_horas, cita_origen_id FROM {DB}.hechos_cita"))


def _indicadores_todos(esperado):
    salida = []
    for caso in esperado["indicadores"]:
        args = (DB, caso["clinica"], caso["desde"], caso["hasta"])
        salida.append([indicador(f, *args) for f in ("a_citas_por_estado.sql", "b_tasa_ausentismo.sql",
                                                      "c_tasa_cancelacion.sql", "d_anticipacion_promedio.sql")])
    return salida


def test_repetir_lote(cargado, esperado):
    """CA3: volver a aplicar CTRL_01 (con su duplicado) y CTRL_02 deja hechos,
    dimensiones e indicadores iguales."""
    antes = _foto()
    ind_antes = _indicadores_todos(esperado)
    dims_antes = sorted(consultar(f"SELECT profesional_sk, profesional_id, vigente_desde FROM {DB}.dim_profesional"))
    from etl.archivos import escribir_json, leer_json
    from etl.config import entorno
    ent = entorno(ENT)
    estado = leer_json(ent.aplicacion)
    estado["aplicados"] = [l for l in estado["aplicados"] if l not in ("CTRL_01", "CTRL_02")]
    escribir_json(ent.aplicacion, estado)
    cli("ciclo", "--entorno", ENT)
    assert _foto() == antes
    assert _indicadores_todos(esperado) == ind_antes
    assert sorted(consultar(f"SELECT profesional_sk, profesional_id, vigente_desde FROM {DB}.dim_profesional")) == dims_antes


def test_reprocesar_periodo(cargado, esperado):
    """E2-6: reconstruir 2026-09 a 2026-12 desde los lotes crudos da lo mismo."""
    antes = _foto()
    cli("ciclo", "--entorno", ENT, "--modo", "reprocesar", "--desde-mes", "2026-09", "--hasta-mes", "2026-12")
    assert _foto() == antes

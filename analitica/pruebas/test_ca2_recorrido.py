"""CA2: recorrido real desde la API hasta el warehouse y Superset, usando el DAG.

Requisitos: E2-1, E2-2, E2-6, E2-8, E2-9.
Preparación: pila completa con la carga inicial hecha. Se reserva por la API
como recepción de Clínica Central Cartago y se corre el DAG de Airflow.
Resultado esperado: el hecho de la cita cambia de estado sin duplicarse, y el
conteo que muestra Superset a la clínica refleja el lote (sin caché vieja).
"""
from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

from conftest import (api, clave_admin_superset, consultar, correr_dag, dataset_id, datos_grafico,
                      token_api, token_superset)

CLINICA = "central-cartago"


def hecho(cita_id: str):
    return consultar(f"SELECT estado, version_aplicada, cita_origen_id, es_reprogramacion "
                     f"FROM analitica.hechos_cita WHERE cita_id = '{cita_id}'")


def espacio_libre(tok: str, saltar: int = 0):
    pacientes = api("GET", "/pacientes?limite=50", tok).json()
    for prof in api("GET", "/profesionales", tok).json():
        for srv in prof.get("servicio_ids") or []:
            for d in range(3, 20):
                fecha = (date.today() + timedelta(days=d)).isoformat()
                r = api("GET", f"/disponibilidad?profesional_id={prof['id']}&servicio_id={srv}&fecha={fecha}", tok)
                espacios = r.json().get("espacios", []) if r.ok else []
                for e in espacios:
                    if saltar:
                        saltar -= 1
                        continue
                    for p in pacientes:
                        yield {"paciente_id": p["id"], "profesional_id": prof["id"], "servicio_id": srv,
                               "inicio": e["inicio"]}


def reservar(tok: str) -> dict:
    for cuerpo in espacio_libre(tok):
        r = api("POST", "/citas", tok, json=cuerpo)
        if r.status_code == 201:
            return r.json()
    pytest.fail("No se encontró un espacio libre para reservar")


def conteo_superset(tok: str, ds: int) -> dict:
    r = datos_grafico(tok, ds, ["citas", "canceladas", "reservadas"], ["clinica_codigo"])
    assert r.status_code == 200, r.text
    return r.json()["result"][0]["data"][0]


@pytest.fixture(scope="module")
def tokens():
    adm = token_superset(*clave_admin_superset())
    return {
        "recepcion": token_api(f"recepcion.{CLINICA}"),
        "superset": token_superset(f"admin.{CLINICA}", os.environ["SUPERSET_CLAVE_CLINICAS"]),
        "ds": dataset_id(adm, "v_citas"),
    }


def test_crear_y_cancelar_llega_al_warehouse_y_a_superset(tokens):
    tok = tokens["recepcion"]
    run = correr_dag()                       # deja el warehouse al día antes de empezar
    assert run["state"] == "success", run
    antes = conteo_superset(tokens["superset"], tokens["ds"])

    cita = reservar(tok)
    run = correr_dag()
    assert run["state"] == "success", run
    assert hecho(cita["id"]) == [("reservada", 1, None, False)]
    medio = conteo_superset(tokens["superset"], tokens["ds"])
    assert medio["citas"] == antes["citas"] + 1
    assert medio["reservadas"] == antes["reservadas"] + 1

    r = api("POST", f"/citas/{cita['id']}/cancelar", tok, json={"motivo": "Prueba CA2"})
    assert r.status_code == 200, r.text
    run = correr_dag()
    assert run["state"] == "success", run
    assert hecho(cita["id"]) == [("cancelada", 2, None, False)]
    despues = conteo_superset(tokens["superset"], tokens["ds"])
    assert despues["citas"] == medio["citas"], "cancelar actualiza el hecho, no agrega otra cita"
    assert despues["canceladas"] == medio["canceladas"] + 1


def test_reprogramacion_concilia_identidades(tokens):
    tok = tokens["recepcion"]
    original = reservar(tok)
    for cuerpo in espacio_libre(tok, saltar=3):
        if cuerpo["profesional_id"] == original["profesional_id"] and cuerpo["servicio_id"] == original["servicio_id"]:
            r = api("POST", f"/citas/{original['id']}/reprogramar", tok, json={"inicio": cuerpo["inicio"]})
            if r.status_code == 201:
                nueva = r.json()
                break
    else:
        pytest.fail("No se pudo reprogramar")
    assert nueva["cita_origen_id"] == original["id"]
    run = correr_dag()
    assert run["state"] == "success", run
    assert hecho(original["id"])[0][0] == "reprogramada"
    assert hecho(nueva["id"]) == [("reservada", 1, original["id"], True)]


def test_dag_sin_cambios_omite_los_pasos_siguientes():
    run = correr_dag()
    assert run["state"] == "success"
    assert run["tareas"]["extraer"] == "success"
    assert run["tareas"]["transformar"] == "skipped"
    assert run["tareas"]["publicar"] == "skipped"

"""CA4: recuperación ante fallas, y E2-2: corte con transacciones concurrentes.

Requisitos: E2-2, E2-3, E2-6, E2-8.
Preparación: entorno 'recuperacion' vacío que extrae del OLTP real con su
propio checkpoint. Las fallas se simulan con MEDICITAS_FALLA, que corta el
proceso en seco (os._exit), sin limpieza.
"""
from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path

import psycopg
import pytest

from conftest import cli, consultar, reiniciar_entorno
from etl.archivos import CODIGO_FALLA_SIMULADA, leer_json
from etl.config import entorno
from etl.lotes import lotes_completos, lotes_incompletos, pendientes

ENT = "recuperacion"
DB = "analitica_recuperacion"
BI = "bi_recuperacion"


def oltp():
    return psycopg.connect(os.environ["OLTP_DSN_ADMIN"], autocommit=True)


def contar_oltp(hasta_seq: int) -> int:
    with oltp() as c:
        return c.execute("SELECT count(*) FROM cita WHERE cambio_seq <= %s", (hasta_seq,)).fetchone()[0]


def cancelar_reservadas(n: int, meses_distintos: bool = True) -> list[str]:
    """Cancela n citas futuras reservadas (en meses distintos si se puede). Devuelve sus ids."""
    with oltp() as c:
        filas = c.execute("""
            SELECT DISTINCT ON (to_char(inicio AT TIME ZONE 'America/Costa_Rica', 'YYYY-MM')) id::text
              FROM cita WHERE estado = 'reservada' AND inicio > now()
             ORDER BY to_char(inicio AT TIME ZONE 'America/Costa_Rica', 'YYYY-MM'), inicio""").fetchall()
        ids = [f[0] for f in filas][:n]
        if len(ids) < n:
            ids += [f[0] for f in c.execute(
                "SELECT id::text FROM cita WHERE estado = 'reservada' AND inicio > now() AND NOT (id::text = ANY(%s)) "
                "LIMIT %s", (ids, n - len(ids))).fetchall()]
        for i in ids:
            c.execute("UPDATE cita SET estado = 'cancelada', motivo_cancelacion = 'Prueba CA4' WHERE id = %s", (i,))
    return ids


def ids_y_estados() -> dict:
    return dict(consultar(f"SELECT cita_id, estado FROM {DB}.hechos_cita"))


@pytest.fixture(scope="module")
def ent():
    return reiniciar_entorno(ENT)


def test_extraccion_interrumpida_no_deja_lote_listo(ent):
    r = cli("extraer", "--entorno", ENT, falla="extraccion_escritura", esperar_codigo=CODIGO_FALLA_SIMULADA)
    assert "FALLA SIMULADA" in r.stdout
    assert lotes_incompletos(ent), "debe quedar el .tmp"
    assert lotes_completos(ent) == []
    assert not ent.checkpoint.exists(), "el checkpoint no se mueve sin un lote validado"

    cli("extraer", "--entorno", ENT)
    lotes = lotes_completos(ent)
    assert len(lotes) == 1
    ckpt = leer_json(ent.checkpoint)
    assert ckpt["ultimo_seq"] == lotes[0]["ventana"]["hasta"]
    # Sin pérdidas: el lote trae exactamente las citas del OLTP hasta el corte.
    assert lotes[0]["conteos"]["cita"] == contar_oltp(ckpt["ultimo_seq"])


def test_falla_antes_del_checkpoint_se_relee_sin_duplicar(ent):
    cancelada = cancelar_reservadas(1)[0]
    cli("extraer", "--entorno", ENT, falla="extraccion_antes_checkpoint", esperar_codigo=CODIGO_FALLA_SIMULADA)
    previo = leer_json(ent.checkpoint)["ultimo_seq"]
    assert len(lotes_completos(ent)) == 2           # el lote quedó completo...
    assert leer_json(ent.checkpoint)["ultimo_seq"] == previo   # ...pero el checkpoint no avanzó
    cli("extraer", "--entorno", ENT)                 # relee la misma ventana
    assert len(pendientes(ent)) == 3

    # La transformación se corta a mitad: no se publica nada.
    cli("ciclo", "--entorno", ENT, falla="transformacion_parcial", esperar_codigo=CODIGO_FALLA_SIMULADA)
    assert consultar(f"SELECT count(*) FROM {DB}.hechos_cita")[0][0] == 0
    assert consultar(f"SELECT estado FROM {DB}.ctl_estado_capa")[0][0] == "disponible"

    cli("ciclo", "--entorno", ENT)
    total = consultar(f"SELECT count(*), count(DISTINCT cita_id) FROM {DB}.hechos_cita")[0]
    assert total[0] == total[1] == contar_oltp(leer_json(ent.checkpoint)["ultimo_seq"])
    assert ids_y_estados()[cancelada] == "cancelada"


def test_publicacion_interrumpida_bloquea_y_se_completa(ent):
    antes = ids_y_estados()
    cambiadas = cancelar_reservadas(2)
    cli("extraer", "--entorno", ENT)
    cli("ciclo", "--entorno", ENT, falla="publicacion_parcial", esperar_codigo=CODIGO_FALLA_SIMULADA)

    # Bloqueada: la bandera dice publicando y la vista de Superset falla.
    assert consultar(f"SELECT estado FROM {DB}.ctl_estado_capa")[0][0] == "publicando"
    with pytest.raises(Exception) as err:
        consultar(f"SELECT count(*) FROM {BI}.v_citas")
    assert "publicacion" in str(err.value).lower()

    cli("recuperar", "--entorno", ENT)
    assert consultar(f"SELECT estado FROM {DB}.ctl_estado_capa")[0][0] == "disponible"
    despues = ids_y_estados()
    assert set(antes) <= set(despues), "ninguna cita ajena al lote desaparece"
    assert all(despues[i] == "cancelada" for i in cambiadas)
    assert consultar(f"SELECT count(*) FROM {BI}.v_citas")[0][0] == len(despues)
    diario = leer_json(sorted(ent.publicaciones.glob("*.json"))[-1])
    assert diario["recuperacion"]["accion"] == "completar"


def test_publicacion_interrumpida_sin_archivos_se_revierte(ent):
    antes = ids_y_estados()
    cambiadas = cancelar_reservadas(2)
    cli("extraer", "--entorno", ENT)
    cli("ciclo", "--entorno", ENT, falla="publicacion_parcial", esperar_codigo=CODIGO_FALLA_SIMULADA)
    abierto = next(d for d in (leer_json(f) for f in ent.publicaciones.glob("*.json")) if d["estado"] == "publicando")
    # Se pierde un directorio nuevo que todavía no se había publicado.
    perdido = next(c for c in abierto["cambios"] if c["estado"] == "pendiente")
    shutil.rmtree(perdido["nueva"])

    cli("recuperar", "--entorno", ENT)
    assert consultar(f"SELECT estado FROM {DB}.ctl_estado_capa")[0][0] == "disponible"
    assert ids_y_estados() == antes, "se vuelve exactamente al estado anterior"
    assert leer_json(ent.publicaciones / f"{abierto['aplicacion_id']}.json")["estado"] == "revertido"
    assert pendientes(ent), "los lotes siguen pendientes para el próximo intento"

    cli("ciclo", "--entorno", ENT)
    despues = ids_y_estados()
    assert all(despues[i] == "cancelada" for i in cambiadas)
    assert set(antes) <= set(despues)


def test_corte_espera_transacciones_en_curso_y_no_deja_huecos():
    """E2-2: una escritura abierta durante el corte queda dentro del corte;
    una escritura posterior recibe un número mayor y cae en el lote siguiente."""
    with oltp() as admin:
        cita = admin.execute("SELECT id::text FROM cita WHERE estado = 'reservada' AND inicio > now() LIMIT 1").fetchone()[0]
    escritor = psycopg.connect(os.environ["OLTP_DSN_ADMIN"])
    escritor.execute("UPDATE cita SET estado = 'cancelada', motivo_cancelacion = 'Prueba corte' WHERE id = %s", (cita,))
    seq_abierta = escritor.execute("SELECT cambio_seq FROM cita WHERE id = %s", (cita,)).fetchone()[0]

    resultado = {}

    def tomar():
        t0 = time.monotonic()
        with psycopg.connect(os.environ["OLTP_DSN_ETL"], autocommit=True) as etl:
            resultado["corte"] = etl.execute("SELECT corte FROM etl_tomar_corte()").fetchone()[0]
        resultado["espera"] = time.monotonic() - t0

    hilo = threading.Thread(target=tomar)
    hilo.start()
    time.sleep(2)
    assert hilo.is_alive(), "el corte debe esperar a la transacción abierta"
    escritor.commit()
    escritor.close()
    hilo.join(30)
    assert resultado["espera"] >= 2
    assert resultado["corte"] >= seq_abierta

    with oltp() as admin:
        otra = admin.execute("SELECT id::text FROM cita WHERE estado = 'reservada' AND inicio > now() LIMIT 1").fetchone()[0]
        admin.execute("UPDATE cita SET estado = 'cancelada', motivo_cancelacion = 'Prueba corte 2' WHERE id = %s", (otra,))
        nueva = admin.execute("SELECT cambio_seq FROM cita WHERE id = %s", (otra,)).fetchone()[0]
    assert nueva > resultado["corte"]

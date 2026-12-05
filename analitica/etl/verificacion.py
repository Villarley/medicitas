"""Verificación después de publicar, desde una sesión nueva del Spark Thrift Server.

Es la misma ruta que usa Superset: si acá se ven los conteos esperados por
partición, el catálogo quedó bien y no hay caché vieja en el servidor.
"""
from __future__ import annotations

from contextlib import closing

from pyhive import hive

from .archivos import ahora_iso, escribir_json, leer_json
from .config import Entorno, env


def conectar(db: str = "default"):
    return hive.connect(host=env("THRIFT_HOST", "spark-thrift"), port=int(env("THRIFT_PORT", "10000")),
                        username="etl", database=db)


def consultar(sql: str, db: str = "default") -> list[tuple]:
    with closing(conectar(db)) as conn, closing(conn.cursor()) as cur:
        cur.execute(sql)
        try:
            return cur.fetchall()
        except TypeError:  # sentencias sin resultado (DDL): PyHive no trae columnas
            return []


def verificar(ent: Entorno, aplicacion_id: str) -> dict:
    diario = leer_json(ent.publicaciones / f"{aplicacion_id}.json")
    if not diario:
        raise RuntimeError(f"No hay diario de publicación para {aplicacion_id}")
    if diario["estado"] != "completado":
        raise RuntimeError(f"{aplicacion_id} está en estado {diario['estado']}, no completado")

    checks = {}
    estado = consultar(f"SELECT estado, ultima_aplicacion_completa FROM {ent.tabla('ctl_estado_capa')}")
    checks["capa_disponible"] = {"ok": estado == [("disponible", aplicacion_id)], "detalle": estado}

    distintos = {}
    for mes, esperado in diario["particiones"].items():
        n = consultar(f"SELECT count(*) FROM {ent.tabla('hechos_cita')} WHERE mes_atencion = '{mes}'")[0][0]
        if n != esperado:
            distintos[mes] = {"esperado": esperado, "thrift": n}
    checks["conteos_por_particion"] = {"ok": not distintos, "detalle": distintos}

    dup = consultar(f"SELECT count(*) FROM (SELECT cita_id FROM {ent.tabla('hechos_cita')} "
                    f"GROUP BY cita_id HAVING count(*) > 1) t")[0][0]
    checks["cita_unica"] = {"ok": dup == 0, "detalle": dup}

    vista = consultar(f"SELECT count(*) FROM {ent.db_bi}.v_citas")[0][0]
    total = consultar(f"SELECT count(*) FROM {ent.tabla('hechos_cita')}")[0][0]
    checks["vista_bi_completa"] = {"ok": vista == total, "detalle": {"v_citas": vista, "hechos": total}}

    ok = all(c["ok"] for c in checks.values())
    reporte = {"aplicacion_id": aplicacion_id, "ok": ok, "checks": checks, "verificado_en": ahora_iso(),
               "metricas": diario.get("metricas"), "inicio": diario.get("inicio"), "fin": diario.get("fin")}
    escribir_json(ent.ejecuciones / f"{aplicacion_id}.json", reporte)
    if not ok:
        raise RuntimeError(f"Verificación fallida: {reporte['checks']}")
    print(f"Verificada {aplicacion_id} desde Spark Thrift Server: {total} citas en el warehouse")
    return reporte

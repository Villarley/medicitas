"""Línea de comandos del ETL. La usan el DAG, el Makefile y las pruebas.

    python -m etl.cli inicializar
    python -m etl.cli extraer [--modo inicial|incremental]
    python -m etl.cli transformar --aplicacion A1 [--modo reprocesar --desde-mes 2026-09 --hasta-mes 2026-10]
    python -m etl.cli validar --aplicacion A1
    python -m etl.cli publicar --aplicacion A1
    python -m etl.cli verificar --aplicacion A1
    python -m etl.cli recuperar
    python -m etl.cli ciclo [--modo inicial|incremental]      (todo lo anterior seguido)
    python -m etl.cli estado

Código de salida 99: no hay nada que hacer (el DAG marca los pasos siguientes como omitidos).
"""
from __future__ import annotations

import argparse
import json
import sys

from .archivos import ahora, ahora_iso, leer_json
from .config import entorno

SIN_TRABAJO = 99


def _id_aplicacion() -> str:
    return "A" + ahora().strftime("%Y%m%dT%H%M%S")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="etl")
    p.add_argument("comando", choices=["inicializar", "extraer", "transformar", "validar", "publicar", "verificar",
                                       "recuperar", "ciclo", "estado", "cargar-control"])
    p.add_argument("--entorno", default="produccion")
    p.add_argument("--modo", default="incremental", choices=["incremental", "inicial", "reprocesar"])
    p.add_argument("--aplicacion")
    p.add_argument("--desde-mes")
    p.add_argument("--hasta-mes")
    p.add_argument("--lotes", help="cargar-control: lotes a registrar, separados por coma")
    a = p.parse_args(argv)
    ent = entorno(a.entorno)

    if a.comando == "estado":
        from .lotes import lotes_incompletos, pendientes
        print(json.dumps({
            "checkpoint": leer_json(ent.checkpoint), "pendientes": [m["lote_id"] for m in pendientes(ent)],
            "incompletos": lotes_incompletos(ent), "aplicados": len(leer_json(ent.aplicacion, {"aplicados": []})["aplicados"]),
        }, indent=2, ensure_ascii=False))
        return 0

    if a.comando == "verificar":
        from .verificacion import verificar
        verificar(ent, a.aplicacion)
        return 0

    from .spark import sesion
    spark = sesion(a.comando)

    if a.comando == "inicializar":
        from .catalogo import inicializar
        inicializar(spark, ent)
        print(f"Catálogo listo: {ent.db}, {ent.db_bi}")
        return 0

    if a.comando == "cargar-control":
        from .control_set import cargar
        cargar(spark, ent, a.lotes.split(",") if a.lotes else None)
        return 0

    if a.comando == "recuperar":
        from .publicacion import recuperar
        print(json.dumps(recuperar(spark, ent), ensure_ascii=False))
        return 0

    if a.comando == "extraer":
        from .extraccion import extraer
        extraer(spark, ent, a.modo)
        return 0

    if a.comando == "transformar":
        from .transformacion import preparar
        m = preparar(spark, ent, a.aplicacion or _id_aplicacion(), a.modo, a.desde_mes, a.hasta_mes)
        return 0 if m else SIN_TRABAJO

    if a.comando == "validar":
        from .calidad import validar
        validar(spark, ent, a.aplicacion)
        return 0

    if a.comando == "publicar":
        from .publicacion import publicar
        publicar(spark, ent, a.aplicacion, a.modo)
        return 0

    if a.comando == "ciclo":
        from .calidad import validar
        from .publicacion import publicar, recuperar
        from .transformacion import preparar
        inicio = ahora_iso()
        recuperar(spark, ent)
        if a.modo in ("inicial", "incremental") and ent.nombre == "produccion":
            from .extraccion import extraer
            extraer(spark, ent, a.modo)
        aplicacion = a.aplicacion or _id_aplicacion()
        if not preparar(spark, ent, aplicacion, a.modo, a.desde_mes, a.hasta_mes):
            return SIN_TRABAJO
        validar(spark, ent, aplicacion)
        publicar(spark, ent, aplicacion, a.modo, inicio)
        spark.stop()
        from .verificacion import verificar
        verificar(ent, aplicacion)
        print(f"APLICACION={aplicacion}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())

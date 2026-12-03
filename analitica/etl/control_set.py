"""Carga del conjunto de control: lotes escritos a mano en datos/control/*.json.

Cada archivo es un lote completo (citas y foto de dimensiones) con el mismo
formato que produce la extracción. Trae a propósito lo que el OLTP no deja
existir: duplicados, una versión atrasada y registros inválidos. Se registran
con el mismo protocolo (.tmp, manifiesto, renombrado) que un lote real.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql.types import TimestampType

from . import esquemas
from .config import Entorno
from .extraccion import registrar_lote_externo

DIR = Path(__file__).resolve().parent.parent / "datos" / "control"


def _fila(registro: dict, esquema) -> tuple:
    salida = []
    for campo in esquema.fields:
        v = registro.get(campo.name)
        if isinstance(campo.dataType, TimestampType) and v is not None:
            try:
                v = datetime.fromisoformat(v.replace("Z", "+00:00"))
            except ValueError:
                v = None  # fecha ilegible: el registro llega con el campo nulo y la validación lo rechaza
        salida.append(v)
    return tuple(salida)


def archivos() -> list[Path]:
    return sorted(DIR.glob("lote_*.json"))


def cargar(spark: SparkSession, ent: Entorno, solo: list[str] | None = None) -> list[str]:
    from .catalogo import inicializar
    inicializar(spark, ent)
    registrados = []
    for f in archivos():
        datos = json.loads(f.read_text(encoding="utf-8"))
        if solo and datos["lote_id"] not in solo:
            continue
        tablas = {t: spark.createDataFrame([_fila(r, esquemas.CRUDOS[t]) for r in datos[t]], esquemas.CRUDOS[t])
                  for t in esquemas.CRUDOS}
        registrar_lote_externo(spark, ent, datos["lote_id"], tablas, tuple(datos["ventana"]))
        registrados.append(datos["lote_id"])
    print(f"Lotes de control registrados en {ent.nombre}: {registrados}")
    return registrados

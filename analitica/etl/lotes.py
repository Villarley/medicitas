"""Lotes crudos: directorio con Parquet por tabla y un _manifiesto.json.

Un lote está listo solo si su directorio final existe (sin sufijo .tmp) y el
manifiesto dice estado 'completo'. El renombrado del directorio es lo último
que pasa, así que una escritura cortada deja un .tmp que nadie procesa.
"""
from __future__ import annotations

from pathlib import Path

from .archivos import leer_json
from .config import Entorno

MANIFIESTO = "_manifiesto.json"


def ruta_lote(ent: Entorno, lote_id: str) -> Path:
    return ent.lotes / lote_id


def lotes_completos(ent: Entorno) -> list[dict]:
    """Lotes listos, ordenados por el fin de su ventana (y luego por id)."""
    if not ent.lotes.exists():
        return []
    salida = []
    for d in ent.lotes.iterdir():
        if not d.is_dir() or d.name.endswith(".tmp"):
            continue
        m = leer_json(d / MANIFIESTO)
        if m and m.get("estado") == "completo":
            salida.append(m)
    return sorted(salida, key=lambda m: (m["ventana"]["hasta"], m["lote_id"]))


def lotes_incompletos(ent: Entorno) -> list[str]:
    if not ent.lotes.exists():
        return []
    return sorted(d.name for d in ent.lotes.iterdir() if d.is_dir() and d.name.endswith(".tmp"))


def aplicados(ent: Entorno) -> set[str]:
    return set(leer_json(ent.aplicacion, {"aplicados": []})["aplicados"])


def pendientes(ent: Entorno) -> list[dict]:
    hechos = aplicados(ent)
    return [m for m in lotes_completos(ent) if m["lote_id"] not in hechos]

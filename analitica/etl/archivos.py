"""Escritura atómica de archivos de control (checkpoint, diario, registros).

Todo archivo de control se escribe en un temporal del mismo directorio, se
sincroniza a disco y se renombra encima del definitivo. Un lector ve el
contenido viejo completo o el nuevo completo, nunca uno a medias.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def ahora() -> datetime:
    return datetime.now(timezone.utc)


def ahora_iso() -> str:
    return ahora().isoformat(timespec="seconds")


def escribir_json(ruta: Path, datos: Any) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, ruta)
    sincronizar_directorio(ruta.parent)


def leer_json(ruta: Path, defecto: Any = None) -> Any:
    if not ruta.exists():
        return defecto
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def sincronizar_directorio(directorio: Path) -> None:
    fd = os.open(directorio, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def renombrar(origen: Path, destino: Path) -> None:
    """Renombrado atómico dentro del mismo volumen."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    os.rename(origen, destino)
    sincronizar_directorio(destino.parent)


CODIGO_FALLA_SIMULADA = 97


def punto_de_falla(nombre: str) -> None:
    """Corta el proceso en seco si MEDICITAS_FALLA apunta a este punto.

    Lo usan las pruebas de recuperación (CA4). Es os._exit y no una excepción:
    simula que el contenedor muere, sin bloques finally ni limpieza.
    """
    if os.environ.get("MEDICITAS_FALLA") == nombre:
        print(f"FALLA SIMULADA en {nombre}", flush=True)
        os._exit(CODIGO_FALLA_SIMULADA)

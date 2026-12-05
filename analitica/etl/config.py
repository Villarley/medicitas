"""Configuración leída del entorno y rutas de cada entorno de datos.

Un "entorno" es una raíz de archivos más un par de bases del catálogo. El de
producción usa /data y las bases analitica y bi. Las pruebas del conjunto de
control usan otro entorno para no mezclar sus datos con los del OLTP.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def env(nombre: str, defecto: str | None = None) -> str:
    valor = os.environ.get(nombre, defecto)
    if valor is None:
        raise RuntimeError(f"Falta la variable de entorno {nombre}")
    return valor


@dataclass(frozen=True)
class Entorno:
    nombre: str
    raiz: Path
    db: str      # hechos, dimensiones y tablas de control
    db_bi: str   # vistas que consume Superset

    @property
    def lotes(self) -> Path:
        return self.raiz / "raw" / "lotes"

    @property
    def staging(self) -> Path:
        return self.raiz / "staging"

    @property
    def warehouse(self) -> Path:
        return self.raiz / "warehouse" / f"{self.db}.db"

    @property
    def control(self) -> Path:
        return self.raiz / "control"

    @property
    def checkpoint(self) -> Path:
        return self.control / "checkpoint_extraccion.json"

    @property
    def aplicacion(self) -> Path:
        return self.control / "aplicacion.json"

    @property
    def publicaciones(self) -> Path:
        return self.control / "publicaciones"

    @property
    def ejecuciones(self) -> Path:
        return self.control / "ejecuciones"

    def tabla(self, nombre: str) -> str:
        return f"{self.db}.{nombre}"

    def ubicacion_tabla(self, nombre: str) -> Path:
        return self.warehouse / nombre


def entorno(nombre: str = "produccion") -> Entorno:
    raiz = Path(env("DATA_ROOT", "/data"))
    if nombre == "produccion":
        return Entorno("produccion", raiz, "analitica", "bi")
    # Entornos de prueba: raíz y bases propias, mismo código.
    return Entorno(nombre, raiz / "pruebas" / nombre, f"analitica_{nombre}", f"bi_{nombre}")


ESTADOS = ("reservada", "atendida", "ausente", "cancelada", "reprogramada")

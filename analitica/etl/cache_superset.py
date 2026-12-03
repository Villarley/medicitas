"""Invalidación de la caché de resultados de Superset.

Superset guarda resultados de gráficos en su Redis (base 1, DATA_CACHE_CONFIG).
Se vacía al bloquear la capa y al liberarla, así ningún gráfico sirve un
resultado anterior a la última carga ni uno armado durante la publicación.
La clave de caché de Superset incluye las cláusulas RLS del usuario, así que
dos clínicas nunca comparten una entrada.
"""
from __future__ import annotations

import os

from .config import Entorno


def invalidar(ent: Entorno) -> bool:
    url = os.environ.get("SUPERSET_REDIS_URL")
    if not url or ent.nombre != "produccion":
        return False
    import redis
    try:
        for db in (1,):  # resultados de gráficos y de datasets
            redis.Redis.from_url(f"{url}/{db}", socket_timeout=5).flushdb()
        return True
    except Exception as e:  # noqa: BLE001 - se registra y la expiración a la hora sigue vigente
        print(f"ADVERTENCIA: no se pudo vaciar la caché de Superset: {e}")
        return False

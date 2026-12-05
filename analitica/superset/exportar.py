"""Exporta el dashboard con sus gráficos, datasets y conexión (API de Superset).

    docker compose exec airflow-scheduler python /opt/medicitas/superset/exportar.py

Deja los YAML en analitica/superset/export/. Es la evidencia versionable de lo
que crea init_superset.py; para restaurar se usa ese script, no estos archivos.
"""
import io
import os
import shutil
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, "/opt/medicitas/pruebas")
from conftest import clave_admin_superset, superset, token_superset  # noqa: E402

tok = token_superset(*clave_admin_superset())
dash = superset("GET", "/api/v1/dashboard/medicitas-indicadores", tok).json()["result"]["id"]
r = superset("GET", f"/api/v1/dashboard/export/?q=!({dash})", tok)
r.raise_for_status()
destino = Path(os.environ.get("EXPORT_DIR", "/opt/medicitas/superset/export"))
shutil.rmtree(destino, ignore_errors=True)
with zipfile.ZipFile(io.BytesIO(r.content)) as z:
    for nombre in z.namelist():
        partes = Path(nombre).parts[1:]  # se quita la carpeta raíz con fecha
        if not partes:
            continue
        salida = destino.joinpath(*partes)
        salida.parent.mkdir(parents=True, exist_ok=True)
        salida.write_bytes(z.read(nombre))
print(f"Exportado en {destino}")

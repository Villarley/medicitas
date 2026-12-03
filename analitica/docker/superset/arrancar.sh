#!/bin/bash
# Arranque de Superset: migra su base, crea el admin (evaluador), carga la
# conexión, datasets, gráficos, dashboard, roles por clínica y RLS, y sirve.
# Todo es idempotente: reiniciar el contenedor no duplica nada.
set -euo pipefail
superset db upgrade
superset fab create-admin \
  --username "$SUPERSET_ADMIN_USER" --password "$SUPERSET_ADMIN_PASSWORD" \
  --firstname Evaluador --lastname MediCitas --email evaluador@medicitas.local || true
superset init
python /app/medicitas/init_superset.py
exec /usr/bin/run-server.sh

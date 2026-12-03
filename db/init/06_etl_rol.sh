#!/bin/bash
# Etapa 2. Cuenta de extracción con permisos mínimos: solo lee columnas
# analíticas de cita y de las dimensiones (los GRANT van en 07_etapa2.sql).
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v etl_pass="$ETL_DB_PASSWORD" <<'EOSQL'
CREATE ROLE medicitas_etl LOGIN NOINHERIT PASSWORD :'etl_pass';
GRANT USAGE ON SCHEMA public TO medicitas_etl;
EOSQL

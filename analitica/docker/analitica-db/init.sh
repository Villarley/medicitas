#!/bin/bash
# Una base por servicio de metadatos. Ninguna guarda hechos del warehouse.
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
     -v hive_pass="$HIVE_DB_PASSWORD" -v airflow_pass="$AIRFLOW_DB_PASSWORD" -v superset_pass="$SUPERSET_DB_PASSWORD" <<'EOSQL'
CREATE ROLE hive LOGIN PASSWORD :'hive_pass';
CREATE ROLE airflow LOGIN PASSWORD :'airflow_pass';
CREATE ROLE superset LOGIN PASSWORD :'superset_pass';
CREATE DATABASE metastore OWNER hive;
CREATE DATABASE airflow OWNER airflow;
CREATE DATABASE superset OWNER superset;
REVOKE ALL ON DATABASE metastore, airflow, superset FROM PUBLIC;
EOSQL

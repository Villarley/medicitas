#!/usr/bin/env bash
# CA1: reinicia Hive Metastore, Spark Thrift Server y Superset y verifica que
# todo sigue consultable desde una sesión nueva. Se corre desde la raíz del repo.
set -euo pipefail
PY="docker compose exec -T"

esperar() {
  for s in "$@"; do
    for i in $(seq 1 60); do
      estado=$(docker inspect -f "{{.State.Health.Status}}" "$(docker compose ps -aq "$s")" 2>/dev/null || echo esperando)
      [ "$estado" = "healthy" ] && break
      sleep 5
    done
    echo "$s: $estado"
  done
}

$PY -e CA1_FASE=antes airflow-scheduler pytest -q -p no:cacheprovider /opt/medicitas/pruebas/test_ca1_reinicio.py
# El metastore primero: el Thrift Server lo necesita para arrancar.
docker compose restart hive-metastore
esperar hive-metastore
docker compose restart spark-thrift superset
esperar spark-thrift superset
$PY -e CA1_FASE=despues airflow-scheduler pytest -q -p no:cacheprovider /opt/medicitas/pruebas/test_ca1_reinicio.py

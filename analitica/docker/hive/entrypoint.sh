#!/bin/bash
# Inicializa el esquema del metastore solo la primera vez y deja el servicio en primer plano.
# Los datos del negocio no viven acá: el metastore guarda esquemas, ubicaciones y particiones.
set -euo pipefail
export HIVE_CONF_DIR=$HIVE_HOME/conf
export HADOOP_CLIENT_OPTS="-Xmx768m ${SERVICE_OPTS:-}"

if $HIVE_HOME/bin/schematool -dbType postgres -info >/tmp/schema-info.log 2>&1; then
  echo "Esquema del metastore ya existe"
else
  echo "Inicializando esquema del metastore"
  $HIVE_HOME/bin/schematool -dbType postgres -initSchema
fi

exec $HIVE_HOME/bin/hive --skiphadoopversion --skiphbasecp --service metastore

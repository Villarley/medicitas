FROM apache/superset:4.1.1
USER root
RUN pip install --no-cache-dir "pyhive[hive_pure_sasl]==0.7.0" "psycopg2-binary==2.9.10" "redis==4.6.0"
COPY superset_config.py /app/pythonpath/superset_config.py
COPY --chmod=755 arrancar.sh /app/medicitas/arrancar.sh
COPY init_superset.py /app/medicitas/init_superset.py
USER superset

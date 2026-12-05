# Hive Metastore 3.1.3 (solo el servicio de catálogo, sin HiveServer2 ni motor Hive).
# El driver de PostgreSQL que trae la imagen (9.4) no soporta SCRAM; se reemplaza.
FROM apache/hive:3.1.3
USER root
RUN rm -f /opt/hive/lib/postgresql-9.4.1208.jre7.jar
ADD --chown=hive:hive https://repo1.maven.org/maven2/org/postgresql/postgresql/42.7.4/postgresql-42.7.4.jar /opt/hive/lib/
COPY --chmod=755 entrypoint.sh /medicitas-entrypoint.sh
USER hive
ENTRYPOINT ["/medicitas-entrypoint.sh"]

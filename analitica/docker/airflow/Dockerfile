# Airflow con Spark en modo local dentro del worker (LocalExecutor).
# Java y Spark se copian de la imagen oficial de Spark para que la versión sea la
# misma que la del Thrift Server y para no depender de apt (sirve en amd64 y arm64).
FROM apache/spark:3.5.3-scala2.12-java17-python3-ubuntu AS spark

FROM apache/airflow:2.10.4-python3.11
USER root
COPY --from=spark /opt/java/openjdk /opt/java/openjdk
COPY --from=spark /opt/spark /opt/spark
ADD https://repo1.maven.org/maven2/org/postgresql/postgresql/42.7.4/postgresql-42.7.4.jar /opt/spark/jars/
RUN chmod 644 /opt/spark/jars/postgresql-42.7.4.jar
ENV JAVA_HOME=/opt/java/openjdk \
    SPARK_HOME=/opt/spark \
    PYTHONPATH=/opt/spark/python:/opt/spark/python/lib/py4j-0.10.9.7-src.zip:/opt/medicitas \
    PYSPARK_PYTHON=python
ENV PATH=$JAVA_HOME/bin:$SPARK_HOME/bin:$PATH
USER airflow
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

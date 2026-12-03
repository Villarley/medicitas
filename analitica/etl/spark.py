"""Sesión de Spark para los jobs: modo local, catálogo en Hive Metastore, todo en UTC."""
from __future__ import annotations

from pyspark.sql import SparkSession

from .config import env


def sesion(nombre: str) -> SparkSession:
    return (
        SparkSession.builder.appName(f"medicitas-{nombre}")
        .master(env("SPARK_MASTER", "local[2]"))
        .config("spark.driver.memory", env("SPARK_ETL_MEMORIA", "1g"))
        .config("spark.sql.catalogImplementation", "hive")
        .config("spark.hadoop.hive.metastore.uris", env("HIVE_METASTORE_URI", "thrift://hive-metastore:9083"))
        .config("spark.sql.warehouse.dir", f"{env('DATA_ROOT', '/data')}/warehouse")
        .config("spark.sql.session.timeZone", "UTC")
        # Pocas particiones de shuffle: los volúmenes del proyecto son de miles a
        # pocos millones de filas en una sola máquina.
        .config("spark.sql.shuffle.partitions", env("SPARK_PARTICIONES_SHUFFLE", "8"))
        .config("spark.sql.parquet.compression.codec", "snappy")
        .config("spark.sql.sources.partitionOverwriteMode", "static")
        .config("spark.ui.enabled", "false")
        .config("spark.driver.extraJavaOptions", "-Duser.timezone=UTC")
        .enableHiveSupport()
        .getOrCreate()
    )

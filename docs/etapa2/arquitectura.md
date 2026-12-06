---
tags: [etapa2, infraestructura]
---

# Etapa 2: Arquitectura y ejecución local

Vista del sistema completo, conexiones entre componentes e índice de documentos: [../ARQUITECTURA.md](../ARQUITECTURA.md). Este archivo entra en el detalle de los servicios de la capa analítica.

## Recorrido

```mermaid
flowchart LR
  API[API Go] --> OLTP[(PostgreSQL OLTP)]
  OLTP -- "medicitas_etl, solo SELECT\nrango de cambio_seq" --> EXT[Spark: extracción por lotes]
  EXT --> RAW[/"/data/raw/lotes\nParquet + manifiesto"/]
  RAW --> TRF[Spark: transformación\nvalidación + cuarentena]
  TRF --> STG[/"/data/staging"/]
  STG --> PUB[Publicación\ndiario + SET LOCATION]
  PUB --> WH[/"/data/warehouse\nParquet"/]
  PUB -. esquemas, ubicaciones, particiones .-> HMS[(Hive Metastore)]
  HMS --- THR[Spark Thrift Server]
  WH --- THR
  THR --> SUP[Superset\nroles + RLS]
  AF[Airflow] -. coordina .-> EXT & TRF & PUB
```

Kafka, Neo4j, outbox, MinIO, HDFS, YARN y un Hive independiente quedan fuera, como dice el enunciado. Todo corre con Spark en modo local.

## Servicios

| Servicio | Imagen y versión | Puerto en el anfitrión | Qué hace al arrancar |
|---|---|---|---|
| `db` | postgres:16-alpine | 5432 | Etapa 1 más `06_etl_rol.sh` y `07_etapa2.sql` (versión de cita, secuencia, cuenta ETL) |
| `keycloak`, `redis`, `api` | Etapa 1 | 8080, interno, 8000 | Sin cambios |
| `datos-permisos` | alpine:3.20 | | Crea `/data` en el volumen compartido y se lo da al usuario de Airflow |
| `analitica-db` | postgres:16-alpine | interno | Bases `metastore`, `airflow` y `superset`, una por servicio |
| `hive-metastore` | apache/hive:3.1.3 + driver PostgreSQL 42.7.4 | interno (9083) | Inicializa su esquema la primera vez |
| `spark-thrift` | apache/spark:3.5.3 (Java 17) | 127.0.0.1:10000 | Spark SQL por HiveServer2 contra el metastore |
| `airflow-init` | imagen propia sobre apache/airflow:2.10.4 | | Migra Airflow, crea el admin y el catálogo vacío (`python -m etl.cli inicializar`) |
| `airflow-scheduler` | misma imagen | | LocalExecutor; corre los jobs PySpark |
| `airflow-webserver` | misma imagen | 127.0.0.1:8081 | Consola de Airflow |
| `superset-redis` | redis:7-alpine | interno | Caché de resultados de Superset |
| `superset` | imagen propia sobre apache/superset:4.1.1 + PyHive | 127.0.0.1:8088 | Migra, crea admin, conexión, datasets, gráficos, dashboard, roles y RLS (`init_superset.py`) |

Las consolas de la capa analítica escuchan solo en 127.0.0.1: son del evaluador.

## Volúmenes

| Volumen | Contenido | Quién lo monta |
|---|---|---|
| `pgdata` | OLTP | `db` |
| `datos_analitica` | `/data`: lotes crudos, staging, warehouse Parquet y archivos de control | Airflow (lectura y escritura), `spark-thrift` y `hive-metastore` (solo lectura) |
| `analitica_pgdata` | Metadatos de Hive, Airflow y Superset | `analitica-db` |
| `superset_redis` | Caché de Superset | `superset-redis` |

Todos los procesos que tocan el warehouse ven la misma ruta (`/data/...`) del mismo volumen. El metastore y el Thrift Server lo montan en solo lectura: nunca escriben datos.

```
/data/raw/lotes/<lote>/{cita,clinica,profesional,servicio,especialidad}/  + _manifiesto.json
/data/staging/<aplicacion>/                                                (temporal)
/data/warehouse/analitica.db/hechos_cita/mes_atencion=AAAA-MM/v_<aplicacion>/
/data/warehouse/analitica.db/dim_*/v_<aplicacion>/
/data/control/checkpoint_extraccion.json, aplicacion.json, publicaciones/, ejecuciones/
/data/pruebas/<entorno>/...                                                (entornos de prueba)
```

## Cuentas de servicio

| Cuenta | Dónde | Permisos |
|---|---|---|
| `medicitas_etl` | OLTP | SELECT de columnas analíticas de `cita`, `clinica`, `profesional`, `servicio`, `especialidad`; EXECUTE de `etl_tomar_corte()`; política RLS de solo lectura. Nada de pacientes, notas, usuarios ni bitácora. |
| `hive`, `airflow`, `superset` | `analitica-db` | Dueños de su propia base, nada más |
| `superset@spark-thrift` | Thrift Server | Lo usa la conexión de Superset; los roles de clínica no ven la conexión |
| `evaluador` | Airflow y Superset | Admin, solo para el evaluador |
| `admin.<clinica>` | Superset | Rol `clinica_<codigo>`: ver el dashboard y sus datos, con RLS |

Las claves llegan por `.env` (plantilla en `.env.example`). En el repositorio no hay credenciales reales.

## Recursos medidos

Máquina de prueba: 2 vCPU, 8 GB de RAM, Linux. Con todo arriba y en reposo:

| Contenedor | Memoria |
|---|---|
| spark-thrift | 1,2 GB |
| keycloak | 0,9 GB |
| airflow-webserver | 0,8 GB |
| airflow-scheduler | 0,5 GB (sube a ~1,5 GB mientras corre un job Spark) |
| hive-metastore | 0,4 GB |
| superset | 0,2 GB |
| resto | < 0,1 GB cada uno |

Imágenes: unos 12 GB en disco. Datos con la semilla: 8 MB en `/data`. Un ciclo incremental tarda alrededor de un minuto, casi todo en arrancar la JVM de cada tarea. Recomendado: 8 GB asignados a Docker Desktop.

## Relacionado

- [Extracción por lotes](extraccion.md)
- [Transformación y DAG](etl-y-dag.md)
- [Publicación recuperable](publicacion.md)
- [Seguridad de la capa analítica](seguridad.md)
- [Plan de la Etapa 2](PLAN.md)
- [Inicio](../Inicio.md)

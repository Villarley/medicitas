---
tags: [indice, arquitectura]
---

# Arquitectura de MediCitas

Documento central del sistema completo (Etapa 1 y Etapa 2): qué componentes hay, qué hace cada uno, cómo se conectan y dónde está la documentación de cada parte. Los detalles de cada pieza están en los documentos enlazados.

## 1. Vista general

```mermaid
flowchart LR
  subgraph usuarios[Usuarios]
    U1[Recepción, profesionales,<br/>admins de clínica]
    U2[Admin de clínica<br/>en el dashboard]
    EV[Evaluador]
  end

  subgraph oltp[Etapa 1: Transaccional]
    API[API Go :8000]
    KC[Keycloak :8080]
    R1[(Redis<br/>caché API)]
    PG[(PostgreSQL OLTP :5432)]
  end

  subgraph olap[Etapa 2: Analítica]
    AF[Airflow<br/>scheduler + web :8081]
    SP[Spark<br/>jobs del ETL]
    VOL[/Volumen /data<br/>lotes, staging, warehouse Parquet/]
    HMS[Hive Metastore :9083]
    THR[Spark Thrift Server :10000]
    SS[Superset :8088]
    R2[(Redis<br/>caché Superset)]
    MD[(analitica-db<br/>metadatos)]
  end

  U1 -->|HTTP + JWT| API
  U1 -.->|login| KC
  API -->|JWKS, Admin API| KC
  API -->|SQL, RLS| PG
  API --> R1

  AF -->|cada hora corre| SP
  SP -->|JDBC, medicitas_etl| PG
  SP -->|lee y escribe| VOL
  SP -->|DDL, particiones| HMS
  SP -->|vacía caché| R2
  HMS --> MD
  AF --> MD
  THR --> HMS
  THR -->|lee| VOL
  SS -->|SQL, hive://| THR
  SS --> R2
  SS --> MD

  U2 --> SS
  EV --> SS
  EV --> AF
```

Hay dos mundos que no se mezclan:

1. **El transaccional (Etapa 1).** La API atiende a los usuarios y escribe en PostgreSQL. No sabe que existe la capa analítica.
2. **El analítico (Etapa 2).** Lee del OLTP por lotes con una cuenta de solo lectura y publica un warehouse que solo consulta Superset.

El único punto de contacto es la lectura que hace el ETL. El OLTP no empuja nada: un trigger marca cada cita que cambia (`version`, `cambio_seq`) y Airflow, cada hora, arranca el proceso que va a buscar esos cambios.

## 2. Componentes

### Etapa 1

| Componente | Tecnología | Qué hace en el proyecto | Documentación |
|---|---|---|---|
| API | Go | Reservas, cancelaciones, reprogramaciones, desenlaces, catálogo, pacientes. Contrato `/api/v1`. | [README.md](../README.md), [docs/etapa1/CONTRATO.md](etapa1/CONTRATO.md), [api/CLAUDE.md](../api/CLAUDE.md) |
| Base transaccional | PostgreSQL 16 | Fuente de verdad. Máquina de estados de la cita en triggers, RLS por clínica, perfiles de base por rol. | [docs/etapa1/diseno.md](etapa1/diseno.md), [docs/etapa1/multitenancy.md](etapa1/multitenancy.md), [db/CLAUDE.md](../db/CLAUDE.md) |
| Identidad | Keycloak 26 | Inicio de sesión y tokens. La API solo valida. | [docs/etapa1/identidad.md](etapa1/identidad.md) |
| Caché | Redis 7 | Disponibilidad de agenda, con invalidación por versiones. | [docs/etapa1/cache.md](etapa1/cache.md) |
| Concurrencia | PostgreSQL + Go | Una sola reserva por espacio; reintentos ante deadlock. | [docs/etapa1/concurrencia.md](etapa1/concurrencia.md) |

### Etapa 2

| Componente | Tecnología | Qué hace en el proyecto | Qué no hace | Documentación |
|---|---|---|---|---|
| Orquestador | Airflow 2.10 | Corre el DAG `medicitas_etl` cada hora (o a pedido): extraer, transformar, validar, publicar, verificar. Reintenta y registra. | No procesa datos. | [docs/etapa2/etl-y-dag.md](etapa2/etl-y-dag.md) |
| Motor de procesamiento | Spark 3.5 (PySpark, modo local) | Lee los cambios del OLTP, valida, deduplica, arma dimensiones y hechos, escribe Parquet. | No decide cuándo correr. | [docs/etapa2/extraccion.md](etapa2/extraccion.md), [docs/etapa2/etl-y-dag.md](etapa2/etl-y-dag.md) |
| Almacenamiento | Parquet en el volumen `/data` | Lotes crudos, staging y el warehouse (estrella particionada por mes). | No tiene catálogo propio. | [docs/etapa2/modelo.md](etapa2/modelo.md) |
| Catálogo | Hive Metastore 3.1 | Qué tablas hay, columnas y carpeta de cada partición. Publicar es cambiar esa carpeta. | No guarda datos ni ejecuta consultas. | [docs/etapa2/publicacion.md](etapa2/publicacion.md) |
| Servidor SQL | Spark Thrift Server | Spark SQL encendido como servidor (protocolo HiveServer2) para que Superset y otros manden consultas. | No escribe (volumen en solo lectura). | [docs/etapa2/arquitectura.md](etapa2/arquitectura.md) |
| Visualización | Superset 4.1 | Dashboard de los cuatro indicadores, métricas, filtros, un rol y una regla RLS por clínica, caché de resultados. | No se conecta al OLTP. | [docs/etapa2/indicadores.md](etapa2/indicadores.md), [docs/etapa2/seguridad.md](etapa2/seguridad.md) |
| Metadatos | PostgreSQL (`analitica-db`) | Bases separadas para el metastore, Airflow y Superset. | No guarda hechos. | [docs/etapa2/arquitectura.md](etapa2/arquitectura.md) |

## 3. Conexiones

Cada flecha del diagrama, con su protocolo, su cuenta y para qué existe. Todo va por la red interna de Compose salvo lo marcado como anfitrión.

| Desde | Hacia | Protocolo y puerto | Cuenta | Para qué |
|---|---|---|---|---|
| Cliente (anfitrión) | `api` | HTTP 8000 | JWT de Keycloak | Usar el sistema |
| Cliente (anfitrión) | `keycloak` | HTTP 8080 | usuario y clave | Obtener el token |
| `api` | `keycloak` | HTTP 8080 | client `medicitas-api` | Llaves JWKS; alta y baja de usuarios |
| `api` | `db` | PostgreSQL 5432 | `medicitas_app` → `SET ROLE db_<perfil>`, `app.clinica_id` | Todas las operaciones, con RLS |
| `api` | `redis` | Redis 6379 | | Caché de disponibilidad |
| `airflow-scheduler` (jobs Spark) | `db` | JDBC y psycopg, 5432 | `medicitas_etl` (solo SELECT de columnas analíticas, EXECUTE de `etl_tomar_corte()`) | Corte y extracción |
| `airflow-scheduler` | volumen `/data` | archivos | usuario 50000 | Escribir lotes, staging y warehouse |
| `airflow-scheduler` | `hive-metastore` | Thrift 9083 | | Crear tablas, cambiar ubicaciones de particiones |
| `airflow-scheduler` | `spark-thrift` | HiveServer2 10000 | `etl` | Verificar la publicación desde una sesión nueva |
| `airflow-scheduler` | `superset-redis` | Redis 6379 (base 1) | | Vaciar la caché al publicar |
| `airflow-*` | `analitica-db` | PostgreSQL 5432 | `airflow` | Estado de Airflow |
| `hive-metastore` | `analitica-db` | PostgreSQL 5432 | `hive` | Guardar el catálogo |
| `hive-metastore` | volumen `/data` | archivos, solo lectura | | Comprobar rutas |
| `spark-thrift` | `hive-metastore` | Thrift 9083 | | Saber dónde están las tablas |
| `spark-thrift` | volumen `/data` | archivos, solo lectura | | Leer el Parquet |
| `superset` | `spark-thrift` | HiveServer2 10000 (`hive://superset@spark-thrift:10000/bi`) | `superset` | Consultas de los gráficos |
| `superset` | `analitica-db` | PostgreSQL 5432 | `superset` | Usuarios, roles, gráficos |
| `superset` | `superset-redis` | Redis 6379 | | Caché de resultados |
| Evaluador (anfitrión) | `superset`, `airflow-webserver`, `spark-thrift` | 127.0.0.1:8088, 8081, 10000 | `evaluador` | Consolas administrativas |

Lo que **no** está conectado, a propósito: Superset con el OLTP; la API con cualquier pieza de la Etapa 2; el metastore y el Thrift Server con permiso de escritura sobre los datos.

## 4. Flujo de un dato, de la API al dashboard

| Paso | Dónde | Qué pasa | Documento |
|---|---|---|---|
| 1 | API → PostgreSQL | Recepción cancela una cita. En la misma transacción, el trigger `cita_zz_version` sube `version` y asigna un `cambio_seq` nuevo. | [docs/etapa2/extraccion.md](etapa2/extraccion.md) |
| 2 | Airflow | Al cumplirse la hora, el scheduler lanza una corrida de `medicitas_etl`. | [docs/etapa2/etl-y-dag.md](etapa2/etl-y-dag.md) |
| 3 | Spark → PostgreSQL | `etl_tomar_corte()` fija hasta dónde leer; Spark lee las citas entre el checkpoint y el corte y escribe un lote Parquet. El checkpoint avanza. | [docs/etapa2/extraccion.md](etapa2/extraccion.md) |
| 4 | Spark | Valida (lo malo va a cuarentena), se queda con la versión mayor, arma la partición del mes afectado en staging. | [docs/etapa2/etl-y-dag.md](etapa2/etl-y-dag.md), [docs/etapa2/modelo.md](etapa2/modelo.md) |
| 5 | Spark | Revisa integridad: sin duplicados, sin citas perdidas, llaves válidas. | [docs/etapa2/modelo.md](etapa2/modelo.md) |
| 6 | Spark → Hive Metastore | Bandera en "publicando", cambio de carpeta de la partición, bandera en "disponible", vaciado de caché. | [docs/etapa2/publicacion.md](etapa2/publicacion.md) |
| 7 | Superset → Thrift → Parquet | El próximo gráfico que se abre consulta el warehouse y muestra la cita cancelada, solo a su clínica. | [docs/etapa2/indicadores.md](etapa2/indicadores.md), [docs/etapa2/seguridad.md](etapa2/seguridad.md) |

Latencia: hasta una hora (la frecuencia del DAG). El dashboard muestra la hora de la última carga.

## 5. Garantías y dónde se aseguran

| Garantía | Mecanismo | Documento | Prueba |
|---|---|---|---|
| Una clínica no ve datos de otra (OLTP) | RLS en PostgreSQL con `app.clinica_id` | [docs/etapa1/multitenancy.md](etapa1/multitenancy.md) | `api/pruebas/aislamiento_test.go` |
| Un espacio no se reserva dos veces | Restricciones y triggers + reintentos | [docs/etapa1/concurrencia.md](etapa1/concurrencia.md) | `api/pruebas/carrera_test.go`, `deadlock_test.go` |
| La extracción no pierde cambios | Secuencia + `LOCK SHARE` en el corte + checkpoint después de validar | [docs/etapa2/extraccion.md](etapa2/extraccion.md) | `analitica/pruebas/test_ca4_recuperacion.py` |
| Repetir un lote no cambia nada | Versión por cita; una fila por cita | [docs/etapa2/publicacion.md](etapa2/publicacion.md) | `test_control.py::test_repetir_lote` |
| No hay resultados parciales | Publicación por ubicación, diario, bandera con `assert_true` | [docs/etapa2/publicacion.md](etapa2/publicacion.md) | `test_ca4_recuperacion.py` |
| Una clínica no ve datos de otra (dashboard) | Rol y RLS por clínica en Superset | [docs/etapa2/seguridad.md](etapa2/seguridad.md) | `test_ca7_aislamiento.py` |
| Los indicadores son correctos | Conjunto de control calculado a mano | [docs/etapa2/indicadores.md](etapa2/indicadores.md) | `test_control.py`, `test_ca6_superset.py` |
| Nada de pacientes en la analítica | Permisos por columna de `medicitas_etl` | [docs/etapa2/seguridad.md](etapa2/seguridad.md) | [docs/etapa2/extraccion.md](etapa2/extraccion.md) |

## 6. Despliegue

Todo corre con `docker compose up --build -d` (o `make arrancar`). Servicios, imágenes, puertos, volúmenes y recursos medidos: [docs/etapa2/arquitectura.md](etapa2/arquitectura.md). Comandos de uso: [README.md](../README.md) y `Makefile`.

## 7. Índice de documentación

| Tema | Documento |
|---|---|
| Contexto rápido de la Etapa 2 | [docs/etapa2/CONTEXTO.md](etapa2/CONTEXTO.md) |
| Plan y reparto | [docs/etapa2/PLAN.md](etapa2/PLAN.md) |
| Modelo relacional | [docs/etapa1/diseno.md](etapa1/diseno.md) |
| Multi-tenancy | [docs/etapa1/multitenancy.md](etapa1/multitenancy.md) |
| Concurrencia | [docs/etapa1/concurrencia.md](etapa1/concurrencia.md) |
| Identidad | [docs/etapa1/identidad.md](etapa1/identidad.md) |
| Caché de la API | [docs/etapa1/cache.md](etapa1/cache.md) |
| Pruebas Etapa 1 | [docs/etapa1/pruebas.md](etapa1/pruebas.md) |
| Servicios de la capa analítica | [docs/etapa2/arquitectura.md](etapa2/arquitectura.md) |
| Extracción | [docs/etapa2/extraccion.md](etapa2/extraccion.md) |
| Transformación y DAG | [docs/etapa2/etl-y-dag.md](etapa2/etl-y-dag.md) |
| Modelo dimensional | [docs/etapa2/modelo.md](etapa2/modelo.md) |
| Publicación | [docs/etapa2/publicacion.md](etapa2/publicacion.md) |
| Indicadores y Superset | [docs/etapa2/indicadores.md](etapa2/indicadores.md) |
| Seguridad analítica | [docs/etapa2/seguridad.md](etapa2/seguridad.md) |
| Pruebas Etapa 2 | [docs/etapa2/pruebas.md](etapa2/pruebas.md) |
| Optimización | [docs/etapa2/optimizacion.md](etapa2/optimizacion.md) |
| Uso de IA | [docs/declaracion-ia.md](declaracion-ia.md) |
| Contexto para asistentes de IA | [CLAUDE.md](../CLAUDE.md), [api/CLAUDE.md](../api/CLAUDE.md), [db/CLAUDE.md](../db/CLAUDE.md), [analitica/CLAUDE.md](../analitica/CLAUDE.md) |

## Relacionado

- [Inicio](Inicio.md)
- [Arquitectura de la Etapa 2](etapa2/arquitectura.md)
- [Contrato técnico de la Etapa 1](etapa1/CONTRATO.md)
- [Contexto de la Etapa 2](etapa2/CONTEXTO.md)
- [Mapa para asistentes de IA](../CLAUDE.md)
- [Declaración de uso de IA](declaracion-ia.md)

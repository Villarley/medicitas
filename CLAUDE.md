# MediCitas: contexto para asistentes de IA

Este archivo lo lee Claude Code al abrir el repositorio. Dice qué es el proyecto, dónde está cada cosa y qué reglas seguir. Los detalles están en los documentos que se enlazan; acá solo va el mapa. Hay archivos [CLAUDE.md](CLAUDE.md) más específicos en `api/`, `db/` y `analitica/` que se cargan al trabajar en esas carpetas.

## Qué es

Plataforma SaaS de citas médicas para varias clínicas, con los datos de cada clínica aislados. Proyecto de Bases de Datos II (TEC, IC-4302). Grupo: Santiago Villarreal y Fabián Sánchez.

- **Etapa 1 (OLTP):** API en Go sobre PostgreSQL 16, con Keycloak, Redis, RLS por clínica y control de concurrencia. La versión entregada es el commit `0374fcf`.
- **Etapa 2 (OLAP):** capa analítica por lotes. Airflow arranca cada hora un proceso con Spark que lee los cambios del OLTP y escribe un warehouse en Parquet catalogado en Hive Metastore. Superset lo consulta por Spark Thrift Server.

Arquitectura completa, componentes y conexiones: **[docs/ARQUITECTURA.md](docs/ARQUITECTURA.md)**. Empezar siempre por ahí.

## Mapa: componente, código, documentación

| Componente | Código | Documentación |
|---|---|---|
| Modelo relacional, reglas, RLS | `db/init/01..04_*.sql` | [docs/etapa1/diseno.md](docs/etapa1/diseno.md), [docs/etapa1/multitenancy.md](docs/etapa1/multitenancy.md) |
| Concurrencia (reservas, deadlock) | `api/internal/citas`, `db/init/02_reglas.sql` | [docs/etapa1/concurrencia.md](docs/etapa1/concurrencia.md) |
| Identidad (Keycloak, tokens) | `api/internal/auth`, `api/internal/identidad`, `keycloak/` | [docs/etapa1/identidad.md](docs/etapa1/identidad.md) |
| Caché de disponibilidad | `api/internal/cache`, `api/internal/disponibilidad` | [docs/etapa1/cache.md](docs/etapa1/cache.md) |
| Contrato de la API | `api/internal/http` | [README.md](README.md) (sección Contrato), [docs/etapa1/CONTRATO.md](docs/etapa1/CONTRATO.md) |
| Semilla de datos | `scripts/generar_semilla.py` → `db/init/05_semilla.sql`, `keycloak/medicitas-realm.json` | [README.md](README.md) |
| Versión de cita y corte del ETL | `db/init/06_etl_rol.sh`, `db/init/07_etapa2.sql` | [docs/etapa2/extraccion.md](docs/etapa2/extraccion.md) |
| Extracción por lotes | `analitica/etl/extraccion.py`, `lotes.py` | [docs/etapa2/extraccion.md](docs/etapa2/extraccion.md) |
| Transformación y cuarentena | `analitica/etl/transformacion.py`, `dimensiones.py`, `calidad.py` | [docs/etapa2/etl-y-dag.md](docs/etapa2/etl-y-dag.md) |
| Modelo dimensional y SCD2 | `analitica/etl/esquemas.py`, `catalogo.py`, `dimensiones.py` | [docs/etapa2/modelo.md](docs/etapa2/modelo.md) |
| Publicación y recuperación | `analitica/etl/publicacion.py`, `verificacion.py` | [docs/etapa2/publicacion.md](docs/etapa2/publicacion.md) |
| DAG de Airflow | `analitica/dags/medicitas_etl.py` | [docs/etapa2/etl-y-dag.md](docs/etapa2/etl-y-dag.md) |
| Indicadores | `analitica/sql/indicadores/*.sql`, `analitica/docker/superset/init_superset.py` | [docs/etapa2/indicadores.md](docs/etapa2/indicadores.md) |
| Superset, roles y RLS | `analitica/docker/superset/` | [docs/etapa2/seguridad.md](docs/etapa2/seguridad.md) |
| Servicios de la capa analítica | `docker-compose.yml`, `analitica/docker/` | [docs/etapa2/arquitectura.md](docs/etapa2/arquitectura.md) |
| Pruebas Etapa 1 | `api/pruebas/` | [docs/etapa1/pruebas.md](docs/etapa1/pruebas.md) |
| Pruebas Etapa 2 | `analitica/pruebas/`, `analitica/datos/control/` | [docs/etapa2/pruebas.md](docs/etapa2/pruebas.md) |
| Optimización (E2-12) | `analitica/rendimiento/` | [docs/etapa2/optimizacion.md](docs/etapa2/optimizacion.md) |
| Plan, estado y reparto | | [docs/etapa2/PLAN.md](docs/etapa2/PLAN.md), [docs/etapa2/CONTEXTO.md](docs/etapa2/CONTEXTO.md) |
| Uso de IA | | [docs/declaracion-ia.md](docs/declaracion-ia.md) |

## Comandos

```
cp .env.example .env
make arrancar          # docker compose up --build -d (toda la pila)
make carga-inicial     # primer lote al warehouse
make dag               # corrida incremental por Airflow
make estado            # checkpoint y lotes pendientes
make pruebas           # Etapa 1 + Etapa 2 + CA1 (~25 min)
make pruebas-etapa1    # solo go test
make control           # solo el conjunto de control
make limpiar           # borra todo, incluidos volúmenes
```

Las pruebas de la Etapa 2 corren dentro de `airflow-scheduler`: `docker compose exec airflow-scheduler pytest -v /opt/medicitas/pruebas/<archivo>`. Las de la Etapa 1, dentro de `api`: `docker compose exec api go test -count=1 ./...`.

Consolas: Superset http://localhost:8088, Airflow http://localhost:8081, Spark SQL `jdbc:hive2://localhost:10000/analitica`. Claves en `.env`.

## Reglas al cambiar algo

1. **No romper la Etapa 1.** La API no se modifica para la Etapa 2. Después de tocar `db/init` o la API, correr `make pruebas-etapa1`.
2. **El OLTP se toca solo con scripts de `db/init`.** Esos scripts corren solo con un volumen vacío: para probar un cambio, `make limpiar && make arrancar`.
3. **`05_semilla.sql` y `medicitas-realm.json` son generados.** Se editan en `scripts/generar_semilla.py` o en `keycloak/realm-base.json` y se regeneran.
4. **La cuenta `medicitas_etl` no lee datos de pacientes.** Ninguna columna nueva de paciente, nota o motivo de cancelación entra a la extracción.
5. **Todo procesamiento de datos del ETL es Spark** (DataFrames o Spark SQL), con esquema explícito. Nada de pandas ni bucles por fila.
6. **Nunca sobrescribir un directorio visible del warehouse.** Se escribe en uno nuevo y se publica con `SET LOCATION` (ver [docs/etapa2/publicacion.md](docs/etapa2/publicacion.md)).
7. **Un cambio de comportamiento lleva su prueba** en `api/pruebas` o `analitica/pruebas`, y se actualiza el documento de esa parte y la matriz de [docs/etapa2/pruebas.md](docs/etapa2/pruebas.md).
8. **Si cambian las fórmulas de los indicadores,** se cambian en los `.sql`, en las métricas de `init_superset.py` y en `analitica/datos/control/esperado.json` (recalculado a mano).

## Convenciones

- Idioma: español en código, comentarios, documentos y mensajes de commit.
- Commits en imperativo y cortos ("Agrega ...", "Corrige ..."), **sin líneas de coautoría de IA**. El uso de IA se declara en [docs/declaracion-ia.md](docs/declaracion-ia.md).
- Trabajo por ramas y PR contra `main`. Cada integrante hace commits con su usuario.
- Secretos solo en `.env` (no se versiona). `.env.example` trae valores de desarrollo.

## Pendientes conocidos

Ninguno en el código. Fechas de entrega y defensa en la tabla de estado de [docs/etapa2/CONTEXTO.md](docs/etapa2/CONTEXTO.md).

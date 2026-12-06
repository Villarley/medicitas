---
tags: [etapa2, plan]
---

# MediCitas: Contexto del proyecto (Etapa 2)

Documento para ponerse al día rápido: qué es el proyecto, qué se pidió, qué está hecho, dónde está cada cosa y qué falta. Sirve para leerlo antes de revisar el código o para cargarlo como contexto en otra herramienta.

Actualizado: 3 de diciembre de 2026.

## 1. Datos generales

| | |
|---|---|
| Curso | Bases de Datos II (IC-4302), TEC, prof. Kenneth Obando |
| Grupo | Santiago Villarreal y Fabián Sánchez (grupo de dos) |
| Repositorio | https://github.com/Villarley/medicitas (el mismo de la Etapa 1) |
| Rama de trabajo | `etapa2-olap` (main queda con la Etapa 1) |
| Versión de la Etapa 1 | commit `0374fcf`, tag `etapa-1` (falta subirlo) |
| Enunciado | `PY-Etapa2-OLAP.pdf` |

## 2. Qué es MediCitas

Sistema de reservas de citas para varias clínicas (central-cartago, san-pedro, bella-vista). Cada clínica tiene profesionales con especialidad, servicios con duración y horarios. Recepción reserva, cancela y reprograma; el profesional registra el desenlace (atendida o ausente).

Etapa 1 (entregada): API en Go sobre PostgreSQL 16 con Keycloak para identidad, Redis como caché, RLS por clínica en la base, máquina de estados de la cita con triggers, control de concurrencia (no se puede reservar dos veces el mismo espacio) y pruebas de carrera y deadlock. Todo corre con `docker compose up`.

Estados de una cita: `reservada` → `atendida` | `ausente` | `cancelada` | `reprogramada`. Reprogramar no edita la cita: la deja en `reprogramada` y crea otra con `cita_origen_id` apuntando a la original.

## 3. Qué pide la Etapa 2

Una capa analítica por lotes sobre el mismo sistema, sin tocar el comportamiento de la API:

| Req. | Resumen |
|---|---|
| E2-1 | Datos de origen: qué se extrae del OLTP y cómo se detectan los cambios |
| E2-2 | Selección incremental con punto de control, sin huecos ni empates |
| E2-3 | Lotes recuperables: una falla no deja un lote a medias como si estuviera listo |
| E2-4 | Carga inicial e incremental, sin huecos entre las dos |
| E2-5 | Transformaciones en PySpark: esquema explícito, validación, cuarentena, deduplicación |
| E2-6 | DAG de Airflow con reintentos, parámetros y métricas |
| E2-7 | Warehouse en estrella, Parquet, catalogado en Hive Metastore, particionado |
| E2-8 | Actualizaciones idempotentes y publicación sin resultados parciales |
| E2-9 | Cuatro indicadores en Spark SQL y en Superset |
| E2-10 | Aislamiento por clínica y privacidad (roles + RLS en Superset) |
| E2-11 | Todo levanta con Docker Compose, sin pasos manuales |
| E2-12 | Una optimización medida (plan de ejecución, al menos tres corridas por variante) |
| SCD | Grupo de dos: SCD tipo 1. Hicimos tipo 2 en `dim_profesional` (cubre el tipo 1). |

Indicadores:

| | Fórmula |
|---|---|
| a | Citas por estado en el periodo |
| b | Ausentismo = ausentes / (atendidas + ausentes) |
| c | Cancelación = canceladas / (reservadas + atendidas + ausentes + canceladas) |
| d | Anticipación promedio = promedio de (inicio − creación) en horas, sin reprogramadas |

Denominador cero da "sin datos" (NULL), nunca 0.

Criterios de aceptación: CA1 instalación y reinicio, CA2 recorrido API → warehouse → Superset, CA3 repetir lotes, CA4 recuperación ante fallas, CA5 cuarentena y orden de versiones, CA6 indicadores correctos, CA7 aislamiento, CA8 regresión de la Etapa 1 y optimización.

## 4. Cómo quedó armado

```
API Go → PostgreSQL OLTP
           │ cuenta medicitas_etl (solo lectura de columnas analíticas)
           ▼
   Spark: extracción por rango de cambio_seq  →  /data/raw/lotes/<lote>/ (Parquet + manifiesto)
           ▼
   Spark: transformación, validación, cuarentena  →  /data/staging/<aplicacion>/
           ▼
   Publicación: diario + bandera + ALTER TABLE ... SET LOCATION
           ▼
   /data/warehouse/ (Parquet) catalogado en Hive Metastore
           ▼
   Spark Thrift Server → Superset (un rol y una regla RLS por clínica)
   Airflow coordina todo con el DAG medicitas_etl
```

Servicios nuevos en Compose: `analitica-db` (metadatos de Hive, Airflow y Superset), `hive-metastore` (3.1.3), `spark-thrift` (Spark 3.5.3), `airflow-init`, `airflow-scheduler`, `airflow-webserver` (2.10.4), `superset` (4.1.1), `superset-redis`, `datos-permisos`. Un volumen compartido `datos_analitica` montado en `/data`.

## 5. Decisiones clave (lo que hay que saber defender)

| Tema | Decisión | Por qué |
|---|---|---|
| Detectar cambios | Columnas `version` y `cambio_seq` en `cita`, llenadas por un trigger en la misma transacción | Cancelar o registrar desenlace no cambia el id; la API no se toca |
| Corte sin huecos | `etl_tomar_corte()` hace `LOCK TABLE cita IN SHARE MODE` y lee la secuencia | Espera a las transacciones en curso; lo posterior recibe un número mayor y cae en el siguiente lote. La secuencia no repite, así que no hay empates |
| Checkpoint | Avanza solo después de escribir, releer y validar el lote | Una falla no pierde nada; a lo sumo se relee |
| Lote listo | Se escribe en `<lote>.tmp` y se renombra al final | El renombrado es atómico; un `.tmp` nunca se procesa |
| Grano del hecho | Una fila por cita con su último estado (snapshot acumulativo) | Las versiones reemplazan, no se suman |
| Duplicados y orden | Dentro del lote gana la versión mayor; contra el warehouse solo se aplica una versión mayor | Repetir un lote no cambia nada; una versión atrasada no revierte |
| Partición | `mes_atencion` en hora local de la clínica | Los indicadores filtran por periodo; un lote toca pocos meses |
| Publicación | Cada versión de partición en un directorio nuevo y `SET LOCATION`, con diario | Nunca se sobrescribe lo visible; se puede completar o revertir |
| Sin resultados parciales | Bandera `ctl_estado_capa` y `assert_true` en las vistas de Superset | Durante la publicación las consultas fallan en vez de mostrar datos a medias |
| Caché de Superset | Se vacía al bloquear y al liberar; expira a la hora | No sirve resultados viejos después de una carga |
| SCD2 | Versión del profesional vigente en `creada_en` | La creación no cambia; actualizar el estado no mueve la cita de versión |
| Dimensión faltante | La cita va a cuarentena (`REF_*_FALTANTE`) | En el OLTP no puede pasar; si pasa es un dato inconsistente |
| Privacidad | La cuenta del ETL no puede leer pacientes, notas ni el motivo de cancelación | Nada sensible llega al warehouse |

## 6. Dónde está cada cosa

| Ruta | Qué hay |
|---|---|
| `db/init/06_etl_rol.sh`, `07_etapa2.sql` | Cuenta del ETL, versión de cita, secuencia, función de corte |
| `analitica/etl/` | Jobs PySpark: `extraccion.py`, `transformacion.py`, `dimensiones.py`, `calidad.py`, `publicacion.py`, `verificacion.py`, `catalogo.py`, `cli.py` |
| `analitica/dags/medicitas_etl.py` | DAG de Airflow |
| `analitica/sql/indicadores/` | Los cuatro indicadores en Spark SQL |
| `analitica/docker/` | Imágenes de Hive, Airflow y Superset; `init_superset.py` configura Superset por código |
| `analitica/datos/control/` | Conjunto de control (3 lotes) y `esperado.json` calculado a mano |
| `analitica/pruebas/` | Pruebas CA1 a CA7 (pytest) |
| `analitica/superset/export/` | Exportación del dashboard, gráficos, datasets y conexión |
| `analitica/evidencia/` | Salidas de las pruebas, instalación limpia y capturas del dashboard |
| `docs/etapa2/` | Plan, arquitectura, extracción, ETL y DAG, modelo, publicación, indicadores, seguridad, pruebas, optimización |
| `Makefile` | Comandos de uso |

## 7. Comandos

```
cp .env.example .env
make arrancar            # docker compose up --build -d
make carga-inicial       # primer lote
make dag                 # incremental por Airflow
make estado              # checkpoint y lotes pendientes
make reprocesar DESDE=2026-10 HASTA=2026-11
make pruebas             # Etapa 1 + Etapa 2 + CA1 (unos 25 minutos)
make control             # solo el conjunto de control
make limpiar             # borra todo
```

| Consola | URL | Usuario |
|---|---|---|
| Superset | http://localhost:8088/superset/dashboard/medicitas-indicadores/ | `evaluador` o `admin.<clínica>` |
| Airflow | http://localhost:8081 | `evaluador` |
| Spark SQL | `jdbc:hive2://localhost:10000/analitica` | sin clave |

Claves en `.env`. Recomendado: 8 GB para Docker.

## 8. Estado

| Pieza | Estado |
|---|---|
| E2-1 a E2-11 y SCD2 | Hecho y probado desde una instalación limpia |
| Pruebas | Etapa 1 completa, 22 pruebas de la Etapa 2 y CA1 pasando |
| E2-12 (optimización) | Hecho. Poda de particiones en los indicadores, 1,31 veces en la mediana; informe en [optimizacion.md](optimizacion.md) |
| Tag `etapa-1` | Creado en local sobre `0374fcf`; falta `git push origin etapa-1` |
| Video (hasta 10 min) | Grabado: `video-demo-etapa-2.mp4` en la raíz del repositorio; guion en [video.md](video.md) |
| Declaración de IA | Completa, con las verificaciones del grupo |
| Compose base del profe | No lo tenemos; se armó uno propio con las mismas piezas |
| Fechas de entrega y defensa | Por confirmar en Discord |

## 9. Reparto

| Persona | Le toca |
|---|---|
| Santiago | Extracción, transformación, publicación, DAG, Superset, pruebas CA1 a CA7, documentación técnica |
| Fabián | E2-12 completo (generador de datos de rendimiento, experimento, informe), revisión del dashboard, regresión de la Etapa 1 y video |
| Los dos | Poder seguir un registro de la API a Superset y explicar cada decisión de la sección 5. La defensa es individual. |

Commits sin coautoría de IA; el uso de IA se declara en [declaracion-ia.md](../declaracion-ia.md).

## Relacionado

- [Plan de la Etapa 2](PLAN.md)
- [Arquitectura](arquitectura.md)
- [Pruebas de la Etapa 2](pruebas.md)
- [Guion del video](video.md)
- [Declaración de uso de IA](../declaracion-ia.md)
- [Inicio](../Inicio.md)

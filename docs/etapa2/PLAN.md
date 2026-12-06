---
tags: [etapa2, plan]
---

# Etapa 2: Plan de integración e implementación

Este archivo es el contrato de trabajo de la Etapa 2, igual que [CONTRATO.md](../etapa1/CONTRATO.md) lo fue para la Etapa 1. Si algo cambia, se cambia acá primero.

## 1. Decisiones de entrada

| Tema | Decisión |
|---|---|
| Repositorio | El mismo (`Villarley/medicitas`). El enunciado pide trabajar sobre el sistema y repositorio de la Etapa 1. |
| Versión de la Etapa 1 | Tag `etapa-1` sobre el commit `0374fcf` (último de main antes de la Etapa 2). |
| Rama | Todo el trabajo de la Etapa 2 entra por `etapa2-olap` y se integra a main cuando pase la verificación. |
| Tamaño del grupo | Grupo de dos: Santiago Villarreal y Fabián Sánchez. Para dos basta SCD tipo 1; igual se dejó `dim_profesional` en SCD tipo 2 porque cubre lo que pide el tipo 1 y ya está probado. Clínica y servicio son tipo 1. |
| Entorno base del docente | Todavía no lo tenemos en el repo. Se armó un Compose propio con las mismas piezas (Spark 3.5.3, Hive Metastore 3.1.3, Spark Thrift Server, Superset 4.1.1, Airflow 2.10.4). Cuando llegue el del profe, se reemplazan las imágenes y versiones en `docker-compose.yml` sin tocar los jobs. |
| Lenguaje de las transformaciones | PySpark (exigido). La API sigue en Go. |

## 2. Recorrido de los datos

```
API (Go) ──> PostgreSQL OLTP
                │  cuenta medicitas_etl (solo SELECT de columnas analíticas)
                ▼
     extracción Spark JDBC por rango de cambio_seq  (corte con LOCK SHARE)
                ▼
  /data/raw/lotes/<lote>/        Parquet + _manifiesto.json   (lote listo solo tras renombrar)
                ▼
     transformación PySpark: esquema explícito, validación, cuarentena,
     deduplicación, versión, integración con dimensiones
                ▼
  /data/staging/<lote>/          particiones nuevas + dimensiones
                ▼
     publicación: diario + bandera de bloqueo + ALTER TABLE ... SET LOCATION
                ▼
  /data/warehouse/  tablas Parquet catalogadas en Hive Metastore (base `analitica`)
                ▼
  Spark Thrift Server (HiveServer2, motor Spark) ──> Superset (roles + RLS)
```

Todo lo de `/data` vive en un solo volumen de Docker (`datos_analitica`) montado en la misma ruta en Airflow, Spark Thrift Server y Hive Metastore.

## 3. Servicios nuevos en Compose

| Servicio | Imagen | Para qué |
|---|---|---|
| `analitica-db` | postgres:16-alpine | Metadatos de Hive Metastore, Airflow y Superset (tres bases distintas). No guarda hechos. |
| `hive-metastore` | apache/hive:3.1.3 | Catálogo persistente. |
| `spark-thrift` | apache/spark:3.5.3 | Spark SQL por HiveServer2 para Superset y las pruebas. |
| `airflow-init`, `airflow-webserver`, `airflow-scheduler` | imagen propia sobre apache/airflow:2.10.4 con Java 17 y PySpark 3.5.3 | Orquestación. Los jobs corren Spark en modo local dentro del worker. |
| `superset-init`, `superset` | imagen propia sobre apache/superset:4.1.1 con PyHive | Dashboard, roles por clínica y RLS. |
| `superset-redis` | redis:7-alpine | Caché de resultados de Superset (separada de la caché de la API). |
| `datos-permisos` | alpine | Prepara el volumen compartido `/data`. |

## 4. Requisito por requisito

Cada fila dice qué se construye, dónde queda y con qué prueba se demuestra. "Resp." es quién lo defiende en la defensa; quien lo defiende tiene que poder explicarlo completo.

### E2-1: Datos de origen

- Se agregan a `cita` las columnas `version` (1 al crear, +1 en cada cambio) y `cambio_seq` (secuencia global), más `actualizado_en`. Las mantiene un trigger en la misma transacción de negocio, así que crear, cancelar, reprogramar y registrar desenlace las mueven sin tocar la API.
- A `profesional` se le agrega `actualizado_en` para fechar los cambios de especialidad (lo usa SCD2).
- Esquema de extracción documentado en [extraccion.md](extraccion.md). No se extraen pacientes, notas, contactos ni el texto del motivo de cancelación.
- Archivos: `db/init/06_etl_rol.sh`, `db/init/07_etapa2.sql`.
- Prueba: CA2 (la API crea y cancela, el lote siguiente lo trae con la versión nueva).

### E2-2: Selección incremental y punto de control

- Ventana: `cambio_seq > checkpoint AND cambio_seq <= corte`.
- El corte lo da `etl_tomar_corte()`: toma `LOCK TABLE cita IN SHARE MODE` (espera a que confirmen las escrituras en curso y frena las nuevas unos milisegundos), lee el último valor de la secuencia y suelta el candado. Cualquier escritura posterior recibe un número mayor y cae en el lote siguiente.
- Por qué no el máximo `id` ni `actualizado_en`: el id no cambia cuando se cancela una cita y dos transacciones pueden tener la misma marca de tiempo o confirmar en desorden. La secuencia es única (no hay empates) y el candado elimina las confirmaciones tardías.
- El punto de control solo avanza después de escribir, releer y validar el lote. La aplicación al warehouse lleva su propio registro (`/data/control/aplicacion.json`).
- Prueba: `pruebas/test_extraccion.py` con una transacción abierta durante el corte y una escritura después del corte.

### E2-3: Lotes recuperables

- El lote se escribe en `/data/raw/lotes/<lote>.tmp/`, se relee, se escribe `_manifiesto.json` (lote, ventana, corte, esquema, conteos, estado) y recién ahí se renombra a `/data/raw/lotes/<lote>/`. Un directorio `.tmp` nunca se considera listo.
- Tras una falla se vuelve a extraer desde el último punto de control. Se admite releer.
- Prueba: CA4, matar el proceso en medio de la escritura y reintentar.

### E2-4: Carga inicial e incremental

- La carga inicial es el primer lote con checkpoint 0. Usa el mismo corte. Cuando una cita aparece en la inicial y en un incremental, gana la versión mayor.
- El incremental reconstruye solo las particiones afectadas; nunca borra y recarga todo.
- Comando: `make carga-inicial` (o el DAG con `modo=inicial`).
- Prueba: conteo OLTP contra warehouse después de inicial + incremental.

### E2-5: Transformaciones PySpark

- Esquema explícito (`etl/esquemas.py`), validación de campos, fechas en UTC y hora local de la clínica, deduplicación dentro del lote (versión mayor) y entre ejecuciones (versión aplicada en el hecho), integración con dimensiones.
- Rechazados a `cuarentena` (tabla Parquet particionada por lote) con su motivo.
- Prueba: CA5 con el conjunto de control (registros inválidos, versión atrasada).

### E2-6: DAG de Airflow

- DAG `medicitas_etl`: `id_aplicacion` > `recuperar_publicacion` > `extraer` > `transformar` > `validar` > `publicar` > `verificar`. La validación del lote crudo va dentro de `extraer` (antes de darlo por listo); el registro de la ejecución y la invalidación de la caché de Superset van dentro de `publicar`.
- Parámetros: `modo` (`incremental`, `inicial`, `reprocesar`), `desde_mes`, `hasta_mes`, `lote`. Reintentos 2, `max_active_runs=1`, programado cada hora y disparable a mano.
- Métricas por ejecución en `ctl_ejecucion` (leídos, válidos, rechazados, aplicados, tiempos, estado).

### E2-7: Warehouse

- Estrella: `hechos_cita` (snapshot acumulativo, una fila por cita) con `dim_fecha` (rol creación y rol atención), `dim_clinica`, `dim_profesional` (SCD2), `dim_servicio`.
- Partición de los hechos por `mes_atencion` (AAAA-MM en hora local de la clínica). Con los volúmenes del proyecto, partir por día deja archivos diminutos y partir por clínica no sirve a los filtros por periodo.
- Claves sustitutas estables: una dimensión se reconstruye completa pero reutiliza la clave de cada clave de origen ya vista.
- Diccionario en [modelo.md](modelo.md).

### E2-8: Actualizaciones idempotentes y publicación

- Para cada partición afectada se arma la versión nueva = filas previas que no cambiaron + filas ganadoras del lote. Si una cita cambia de partición se reconstruyen la vieja y la nueva.
- Cada versión de partición se escribe en un directorio nuevo y se publica con `ALTER TABLE ... PARTITION (...) SET LOCATION`. Nunca se sobreescribe un directorio visible.
- Diario de publicación en `/data/control/publicaciones/<lote>.json` con cada partición pendiente o completada. Mientras el diario no está completo, la bandera `ctl_estado_capa` dice `publicando` y las vistas que consulta Superset fallan a propósito (`assert_true`). La recuperación completa o revierte usando el diario.
- Prueba: CA3 (repetir lote) y CA4 (interrumpir la publicación a mitad).

### E2-9: Indicadores

- Consultas Spark SQL en `sql/indicadores/` y dashboard en Superset con los cuatro indicadores, filtros de clínica y periodo, desglose por profesional y servicio, y la hora de la última carga.
- Denominador cero da `NULL` (sin datos), nunca 0.
- Prueba: CA6 contra los valores esperados escritos a mano para el conjunto de control.

### E2-10: Aislamiento y privacidad

- Superset con una cuenta y un rol por clínica, RLS sobre todos los datasets, sin SQL Lab ni edición. Admin solo para el evaluador.
- Prueba: CA7 con cuentas restringidas: gráficos, datos del dataset, parámetros manipulados y caché.

### E2-11: Ejecución local

- `cp .env.example .env && docker compose up --build -d` levanta y configura todo, incluido Superset (base, datasets, gráficos, dashboard, roles y RLS por script).
- `Makefile` con `arrancar`, `carga-inicial`, `dag`, `reprocesar`, `recuperar`, `estado`, `pruebas`, `control`, `exportar-superset`, `limpiar`.

### E2-12: Optimización medida (Fabián)

- Fabián elige y mide. Propuesta inicial: la consulta de ausentismo filtrando por fecha de atención sin poda de particiones contra la misma consulta con el predicado sobre `mes_atencion`. Tres ejecuciones por variante, plan con `EXPLAIN FORMATTED`, mismo resultado.
- Guía en [optimizacion.md](optimizacion.md) (esqueleto listo para que Fabián lo complete).

### SCD tipo 2 (opcional para grupos de dos; se incluye)

- `dim_profesional` con `profesional_sk` por versión, `vigente_desde`, `vigente_hasta`, `es_actual`. Instante de negocio: `cita.creada_en`.
- Cambio detectado por hash de atributos; `vigente_desde` sale de `profesional.actualizado_en`. Repetir el mismo cambio no crea otra versión.
- Prueba en el conjunto de control: citas antes y después de un cambio de especialidad.

## 5. Pruebas obligatorias

| CA | Archivo | Qué verifica |
|---|---|---|
| CA1 | `pruebas/ca1_reinicio.sh` + `test_ca1_reinicio.py` | Tablas consultables desde sesión nueva tras reiniciar Spark y Metastore; dashboard presente tras reiniciar Superset |
| CA2 | `pruebas/test_ca2_recorrido.py` | API crea, cancela, finaliza y reprograma; el lote siguiente actualiza el warehouse |
| CA3 | `pruebas/test_control.py::test_repetir_lote` y `test_reprocesar_periodo` | Mismo lote dos veces, mismos hechos e indicadores |
| CA4 | `pruebas/test_ca4_recuperacion.py` | Extracción interrumpida, tarea interrumpida, publicación interrumpida |
| CA5 | `pruebas/test_control.py::test_cuarentena_y_orden` | Inválidos con motivo; versión vieja no revierte |
| CA6 | `pruebas/test_control.py::test_indicadores_spark_sql` y `test_ca6_superset.py` | Los cuatro indicadores contra `datos/control/esperado.json` |
| CA7 | `pruebas/test_ca7_aislamiento.py` | Superset con cuentas de clínica |
| CA8 | `go test` de la Etapa 1 + experimento de Fabián | Regresión y medición |

## 6. Reparto

| Persona | Le toca | Por qué así |
|---|---|---|
| Santiago | Extracción, transformación, publicación, DAG, Superset, pruebas CA1 a CA7, documentación técnica | Es el recorrido completo que se defiende de punta a punta |
| Fabián | E2-12 completo (generador de datos de rendimiento, experimento, informe), revisar y mejorar el dashboard, correr la regresión de la Etapa 1 y armar el video | Es una pieza que se puede hacer sin bloquear a nadie y que tiene que poder explicar solo |
| Los dos | Leer `docs/etapa2/*.md` y poder seguir un registro desde la API hasta Superset | La defensa es individual |

Fabián trabaja en su propia rama (`fabian/optimizacion`) y abre PR contra `etapa2-olap`. Commits con su usuario para que la autoría quede clara.

## 7. Orden de implementación

1. OLTP: versión, secuencia, cuenta ETL, función de corte. Correr la regresión de la Etapa 1.
2. Compose analítico: metastore, thrift, airflow, superset arriba y hablando entre sí.
3. Extracción y lotes con manifiesto.
4. Transformación y publicación con el conjunto de control.
5. DAG.
6. Indicadores Spark SQL y Superset con RLS.
7. Pruebas CA, documentación, matriz requisito-prueba-evidencia.
8. Fabián: optimización y video.

## 8. Pendientes que no dependen del código

- Fechas de entrega y defensa (Discord). Cuando estén, van a Todoist.
- Confirmar si el profe ya publicó su Compose base.
- Video de hasta 10 minutos y declaración de IA.

## 9. Estado al 3 de diciembre (primera noche)

| Pieza | Estado |
|---|---|
| E2-1 a E2-11, SCD2 | Implementado y probado en la pila local (ver [pruebas.md](pruebas.md)) |
| E2-12 | Hecho ([optimizacion.md](optimizacion.md), scripts y resultados en `analitica/rendimiento/`) |
| Tag `etapa-1` | Creado en local; falta subirlo |
| Video, declaración de IA final | Hecho |

## Relacionado

- [Contexto de la Etapa 2](CONTEXTO.md)
- [Arquitectura](arquitectura.md)
- [Extracción por lotes](extraccion.md)
- [Transformación y DAG](etl-y-dag.md)
- [Modelo dimensional](modelo.md)
- [Publicación recuperable](publicacion.md)
- [Indicadores](indicadores.md)
- [Seguridad de la capa analítica](seguridad.md)
- [Pruebas de la Etapa 2](pruebas.md)
- [Optimización medida](optimizacion.md)
- [Contrato técnico de la Etapa 1](../etapa1/CONTRATO.md)
- [Inicio](../Inicio.md)

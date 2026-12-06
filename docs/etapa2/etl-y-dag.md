---
tags: [etapa2, etl]
---

# Transformación PySpark (E2-5) y DAG de Airflow (E2-6)

## Una aplicación

Una "aplicación" toma todos los lotes completos que todavía no se aplicaron (en orden de ventana) y los lleva al warehouse. El id es `A<run de Airflow>` o `A<fecha>` desde la línea de comandos.

```
transformar (transformacion.py)   lotes crudos -> /data/staging/<aplicacion>/
validar     (calidad.py)          reglas de integridad sobre staging
publicar    (publicacion.py)      staging -> warehouse, con diario y bandera
verificar   (verificacion.py)     conteos desde una sesión nueva del Thrift Server
```

## Transformación

Todo el trabajo es de Spark (DataFrames, ventanas, joins). Python solo arma el plan y escribe archivos de control pequeños.

1. **Esquema explícito.** Cada tabla cruda se lee con su `StructType` (`esquemas.CRUDOS`). Nada se infiere.
2. **Validación de campos.** La primera regla que falla da el motivo:

| Motivo | Regla |
|---|---|
| CITA_ID_INVALIDO | cita_id nulo o que no es UUID |
| CAMPO_OBLIGATORIO_NULO | clínica, profesional o servicio nulos |
| FECHA_INVALIDA | inicio, fin o creación nulos o ilegibles |
| ESTADO_INVALIDO | estado fuera de los cinco conocidos |
| RANGO_INVALIDO | fin <= inicio |
| VERSION_INVALIDA | versión nula o < 1 |
| CIERRE_INCOHERENTE | reservada con fecha de cierre |
| ORIGEN_INVALIDO | cita_origen_id que no es UUID |

3. **Fechas y zonas horarias.** El OLTP guarda `timestamptz`; Spark trabaja en UTC (`spark.sql.session.timeZone=UTC` y la JVM en UTC). La hora local sale de la zona de la clínica (`from_utc_timestamp`) y de ahí el mes y las fechas de atención y creación.
4. **Dimensiones.** Se construyen con claves estables y SCD2 (ver [modelo.md](modelo.md)) y se integran: clínica, servicio de esa clínica, versión del profesional vigente en `creada_en`, fechas. Sin dimensión: rechazo `REF_*_FALTANTE`.
5. **Deduplicación dentro de la corrida.** Ventana por `cita_id` ordenada por versión, `cambio_seq` y lote. Gana la primera; las demás se descartan como `DUPLICADO` (misma versión) o `VERSION_SUPERADA_EN_CORRIDA` (versión menor).
6. **Deduplicación entre ejecuciones.** Se compara con `version_aplicada` del warehouse publicado. Mayor: se aplica. Igual: `VERSION_YA_APLICADA` (un lote repetido). Menor: `VERSION_ANTIGUA` (llegó tarde; no revierte el estado).
7. **Particiones afectadas.** Los meses donde caen las filas a aplicar más los meses donde esas citas estaban antes. Para cada uno: filas que ya estaban y no cambian + filas nuevas. Se escriben en staging, una carpeta por mes.
8. **Cuarentena.** Rechazos (inválidos) y descartes (duplicados, versiones viejas) con motivo, lote, versión y el registro original en JSON.
9. **Conciliación.** `leídos = rechazados + descartados + aplicados` (más `fuera_de_rango` al reprocesar). Si no cuadra, la aplicación falla.

El manifiesto `staging/<aplicacion>/_staging.json` guarda lotes, particiones con su conteo esperado y métricas.

Lo que no hace: pandas, `collect()` de datos de negocio ni bucles Python por fila. Los `collect()` que hay son de conteos y de la lista de meses afectados.

## Reprocesar un periodo

`--modo reprocesar --desde-mes 2026-10 --hasta-mes 2026-11` (o el DAG con esos parámetros) reconstruye esas particiones desde **todos** los lotes crudos guardados: última versión de cada cita del periodo, sin mezclar con lo publicado. Lo usamos para verificar que el warehouse se puede rehacer desde los lotes (`test_control.py::test_reprocesar_periodo` da exactamente lo mismo).

## DAG `medicitas_etl`

```
id_aplicacion > recuperar_publicacion > extraer > transformar > validar > publicar > verificar
```

| Tarea | Comando | Qué hace |
|---|---|---|
| id_aplicacion | Python | Arma el id de la aplicación a partir del `run_id` |
| recuperar_publicacion | `etl.cli recuperar` | Completa o revierte una publicación que haya quedado a medias |
| extraer | `etl.cli extraer --modo ...` | Un lote nuevo si hay cambios desde el checkpoint (no hace nada al reprocesar) |
| transformar | `etl.cli transformar` | Lotes pendientes a staging. Sale con 99 si no hay pendientes y Airflow omite lo que sigue. |
| validar | `etl.cli validar` | Reglas de integridad |
| publicar | `etl.cli publicar` | Diario, bandera, cambios de ubicación, registro de la ejecución |
| verificar | `etl.cli verificar` | Conteos por partición desde el Thrift Server |

| Configuración | Valor | Por qué |
|---|---|---|
| schedule | `@hourly` | Ejecución programada. El DAG nace pausado; `make dag` lo despausa. |
| catchup | False | No se rellenan horas pasadas; el checkpoint ya cubre todo lo pendiente |
| max_active_runs | 1 | Nunca dos publicaciones a la vez |
| retries | 2, cada 30 s | Un reintento de `publicar` primero recupera la publicación anterior |
| execution_timeout | 30 min | |
| params | `modo`, `desde_mes`, `hasta_mes` | Seleccionar modo y periodo sin editar código |

Cada tarea es un proceso aparte. Si falla sale con código distinto de 0, Airflow la marca como fallida y las siguientes quedan en `upstream_failed`; ninguna aparenta éxito. Las fallas se registran además en `/data/control/ejecuciones/fallidas/`.

Métricas por ejecución:

| Dónde | Qué |
|---|---|
| `analitica.ctl_ejecucion` | modo, lotes, leídos, válidos, rechazados, descartados, aplicados, particiones, inicio, fin, duración, estado |
| `/data/control/publicaciones/<aplicacion>.json` | diario completo, con cada cambio de ubicación |
| `/data/control/ejecuciones/<aplicacion>.json` | reporte de verificación |
| `staging/<aplicacion>/_validacion.json` | detalle de cada regla (staging se borra al publicar; el diario guarda qué reglas pasaron) |
| Logs de Airflow | salida de cada tarea, incluido el resumen de cada paso |

Disparar:

```
make dag                                   # incremental
make reprocesar DESDE=2026-10 HASTA=2026-11
```

o desde la consola de Airflow (http://localhost:8081, usuario `evaluador`), "Trigger DAG w/ config".

## Relacionado

- [Extracción por lotes](extraccion.md)
- [Modelo dimensional](modelo.md)
- [Publicación recuperable](publicacion.md)
- [Pruebas de la Etapa 2](pruebas.md)
- [Inicio](../Inicio.md)

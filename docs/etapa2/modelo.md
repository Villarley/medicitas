---
tags: [etapa2, warehouse]
---

# Modelo dimensional (E2-7) y SCD tipo 2

## Estrella

```mermaid
erDiagram
  hechos_cita }o--|| dim_clinica : clinica_sk
  hechos_cita }o--|| dim_profesional : profesional_sk
  hechos_cita }o--|| dim_servicio : servicio_sk
  hechos_cita }o--|| dim_fecha : "fecha_atencion_sk (rol atención)"
  hechos_cita }o--|| dim_fecha : "fecha_creacion_sk (rol creación)"
```

Base `analitica` en Hive Metastore. Todas son tablas Parquet de Spark con `LOCATION` explícita (externas para el metastore). DDL en `analitica/etl/catalogo.py`; esquemas en `analitica/etl/esquemas.py`.

## Grano

`hechos_cita` es un snapshot acumulativo: **una fila por cita**, identificada por `cita_id` dentro de su clínica, con el último estado confirmado. Las versiones de una cita no son filas: cada versión nueva reemplaza a la anterior y queda anotada en `version_aplicada`. Una reprogramación deja dos filas porque en el OLTP son dos citas: la original en estado `reprogramada` y la nueva con `cita_origen_id` apuntando a la original.

## Diccionario

### hechos_cita (partición `mes_atencion`)

| Columna | Tipo | Qué es |
|---|---|---|
| cita_id | string | Clave de la cita en el OLTP (dimensión degenerada). Única en toda la tabla. |
| clinica_sk, profesional_sk, servicio_sk | int | Claves sustitutas. `profesional_sk` es la versión del profesional vigente cuando se creó la cita. |
| fecha_creacion_sk, fecha_atencion_sk | int AAAAMMDD | `dim_fecha` en sus dos roles, en hora local de la clínica |
| estado | string | reservada, atendida, ausente, cancelada o reprogramada |
| es_reprogramacion | boolean | La cita nació de reprogramar otra |
| cita_origen_id | string | Cita original, si es reprogramación |
| inicio_utc, fin_utc, creada_en_utc, cerrada_en_utc | timestamp | Instantes en UTC |
| inicio_local | timestamp | Hora de pared de la clínica (para el mes y la fecha de atención) |
| duracion_min | int | Medida: fin - inicio |
| anticipacion_horas | double | Medida: inicio - creación, en horas |
| version_aplicada | int | Versión de la cita que está en la fila. Ninguna versión menor o igual la reemplaza. |
| cambio_seq | bigint | Número de cambio en el OLTP de esa versión (trazabilidad) |
| lote_id, aplicacion_id | string | Lote del que vino la versión y aplicación que la publicó |
| mes_atencion | string AAAA-MM | Partición: mes de atención programada, hora local |

Medidas aditivas: conteo de citas, `duracion_min`. Semiaditiva o promedio: `anticipacion_horas`. Las tasas no se guardan; se calculan al consultar (ver [indicadores.md](indicadores.md)).

### dim_clinica (SCD1)

| Columna | Qué es |
|---|---|
| clinica_sk | Clave sustituta, estable |
| clinica_id | Clave de origen |
| codigo, nombre, zona_horaria, activa | Atributos; se sobrescriben |

### dim_servicio (SCD1)

`servicio_sk`, `servicio_id`, `clinica_id`, `nombre`, `duracion_min`, `especialidad` (nombre), `activo`.

### dim_profesional (SCD2)

| Columna | Qué es |
|---|---|
| profesional_sk | Clave sustituta **por versión** |
| profesional_id | Clave de origen |
| clinica_id, nombre, especialidad_id, especialidad, activo | Atributos de esa versión |
| vigente_desde | Inicio de la vigencia (incluido). La primera versión arranca en 1900-01-01. |
| vigente_hasta | Fin (excluido). 9999-12-31 en la versión actual. |
| es_actual | Exactamente una por profesional |
| hash_atributos | SHA-256 de (nombre, especialidad_id): lo que se versiona |

### dim_fecha

Del 2020-01-01 al 2035-12-31: `fecha_sk` (AAAAMMDD), fecha, año, trimestre, mes, `mes_anio`, día, día de la semana ISO, nombre del día, fin de semana. Se genera una vez al inicializar el catálogo.

### Tablas de control

| Tabla | Qué es |
|---|---|
| cuarentena (partición `aplicacion_id`) | Rechazos y descartes con motivo y el registro original en JSON |
| ctl_estado_capa | Una fila: `disponible` o `publicando`, última carga completada |
| ctl_ejecucion (partición `aplicacion_id`) | Métricas de cada ejecución |

## Particionamiento

Por `mes_atencion`. Razones:

1. Los cuatro indicadores se filtran por periodo de atención: con el predicado sobre `mes_atencion` Spark lee solo las particiones del periodo.
2. Un lote incremental casi siempre cae en pocos meses (las citas se mueven cerca de su fecha), así que se reconstruyen pocas particiones.
3. Con los volúmenes del proyecto (miles de citas por mes por clínica) una partición por mes deja archivos de cientos de KB. Partir por día dejaría cientos de archivos diminutos; por clínica no ayudaría a filtrar por periodo y multiplicaría las particiones que toca cada lote.

Se usa la hora local de la clínica: una cita a las 21:00 del 31 de octubre en Costa Rica es de octubre aunque en UTC ya sea noviembre (caso incluido en el conjunto de control, cita 7).

Ubicaciones: `/data/warehouse/analitica.db/hechos_cita/mes_atencion=AAAA-MM/v_<aplicacion>/`. Cada versión de una partición tiene su propio directorio (ver [publicacion.md](publicacion.md)).

## Claves sustitutas estables

Las dimensiones se reconstruyen completas en cada aplicación desde la foto del lote más reciente, pero:

1. se lee la dimensión publicada y cada clave de origen conserva su clave sustituta;
2. solo las claves de origen nuevas reciben `max(sk) + número de fila`, en orden de la clave de origen;
3. las claves de origen que ya no vienen en la foto se conservan (en el OLTP no se borran).

La validación (`calidad.py`, regla `dim_*_claves`) compara la dimensión nueva con la publicada y falla si alguna clave cambió.

## Integridad que valida el ETL

El metastore no impone llaves ni unicidad. Antes de publicar, `analitica/etl/calidad.py` revisa sobre staging:

| Regla | Qué revisa |
|---|---|
| conteo_por_particion | Filas escritas por partición = las calculadas |
| cita_unica_en_staging | Una fila por cita |
| obligatorios_no_nulos | Columnas no nulas del esquema |
| referencias_a_dimensiones | Cada clave del hecho existe en su dimensión (las cinco) |
| cita_unica_en_warehouse | La cita no queda también en una partición que no se reconstruye |
| sin_citas_perdidas | Toda cita que estaba en una partición afectada sigue estando |
| sin_retroceso_de_version | Ninguna versión publicada es menor que la que había |
| dim_*_claves | Claves sustitutas únicas y sin cambios |
| dim_profesional_scd2 | Ver abajo |

El reporte queda en `staging/<aplicacion>/_validacion.json`. Si una regla falla no se publica nada.

## Dimensiones que todavía no existen

Cada lote trae la foto completa de las dimensiones tomada después del corte, y el OLTP no deja crear una cita con un profesional o servicio inexistente. Entonces una cita cuya dimensión no aparece es un dato inconsistente (en el conjunto de control, la cita 104 con un profesional inventado). Política: va a `cuarentena` con motivo `REF_CLINICA_FALTANTE`, `REF_SERVICIO_FALTANTE`, `REF_PROFESIONAL_FALTANTE` o `REF_FECHA_FALTANTE`, no se publica y no se inventa un miembro "desconocido". Si el problema se corrige en el origen, la cita vuelve en un lote posterior con una versión mayor.

Lo que se pierde con esta política: una cita que solo existiera con una referencia rota no aparece en los indicadores hasta que se corrija. Lo preferimos a mostrarla bajo un profesional "desconocido" que nadie puede filtrar.

## SCD tipo 2 en dim_profesional

Atributos versionados: nombre y especialidad. Atributos tipo 1 (se sobrescriben en la versión actual): nombre de la especialidad y `activo`.

Instante de negocio para asociar un hecho con una versión: **la creación de la cita** (`creada_en`). Una cita queda con la especialidad que tenía el profesional cuando se reservó. El join es `creada_en >= vigente_desde AND creada_en < vigente_hasta`.

Por qué la creación y no la atención: la creación no cambia nunca, así que actualizar el estado de la cita no la mueve de versión. Con la atención, una cita reservada antes de un cambio y atendida después quedaría con la especialidad nueva aunque se haya agendado con la vieja.

Cómo se detecta un cambio (`analitica/etl/dimensiones.py`):

| Caso | Qué pasa |
|---|---|
| Profesional nuevo | Versión abierta desde 1900-01-01 |
| Mismo hash | Se conserva la versión (y su clave); solo se actualizan atributos tipo 1 |
| Hash distinto y `actualizado_en` posterior a la versión actual | Se cierra la actual en `actualizado_en` y se abre otra desde ahí, con clave nueva |
| Hash distinto pero `actualizado_en` anterior o igual a la versión actual | Foto vieja (lote repetido o atrasado): se ignora |

Repetir el mismo cambio no crea otra versión. Las versiones no se solapan: cada cierre es exactamente el inicio de la siguiente. La validación `dim_profesional_scd2` revisa claves únicas y estables por versión, ninguna versión perdida, una sola actual por profesional, sin intervalos solapados ni invertidos.

Límite declarado: no se resuelven correcciones retroactivas del historial. Si en el OLTP se corrige la especialidad con una fecha anterior a la última versión, ese cambio se ignora (caso 4) en lugar de reescribir versiones pasadas y reasignar hechos ya publicados.

Prueba: `test_control.py::test_scd2_asociacion_historica`. La Dra. Ana Uno pasa de Medicina general a Pediatría el 15 de octubre (lote CTRL_02); las citas 1, 2, 5 y 6 (creadas antes) quedan con Medicina general y la 14 y 15 (creadas después) con Pediatría. `test_repetir_lote` vuelve a aplicar CTRL_01 y CTRL_02 y la dimensión no cambia: la foto de dimensiones siempre sale del lote completo más reciente, y si igual llegara una foto vieja, la regla del caso 4 la ignora.

## Relacionado

- [Transformación y DAG](etl-y-dag.md)
- [Publicación recuperable](publicacion.md)
- [Indicadores](indicadores.md)
- [Optimización medida](optimizacion.md)
- [Inicio](../Inicio.md)

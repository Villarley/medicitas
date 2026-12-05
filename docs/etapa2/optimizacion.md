# Optimización medida (E2-12) · a cargo de Fabián

> Estado: **pendiente**. Este archivo es la guía y la plantilla del informe. Lo completa Fabián con sus propias mediciones y lo tiene que poder defender solo.

## Qué pide el enunciado

Elegir una transformación Spark o una consulta Spark SQL del warehouse, encontrar un cuello de botella con el plan de ejecución o las métricas de Spark, cambiar una cosa y comparar contra la versión inicial. Mismos datos, mismo hardware, mismas condiciones, al menos tres corridas por variante. Una variante más rápida que da otro resultado no cuenta. No se exige una mejora mínima.

## Propuesta (Fabián puede cambiarla)

Consulta: `analitica/sql/indicadores/b_tasa_ausentismo.sql` para un mes.

| Variante | Cambio |
|---|---|
| A (inicial) | Filtra por `f.fecha BETWEEN desde AND hasta` a través de `dim_fecha`. Spark no sabe qué particiones de `hechos_cita` sirven y lee todas. |
| B | Agrega `h.mes_atencion BETWEEN substr(desde, 1, 7) AND substr(hasta, 1, 7)`. Mismo resultado, pero ahora hay poda de particiones. |

Qué mirar en el plan (`EXPLAIN FORMATTED`): en el `FileScan parquet analitica.hechos_cita`, la línea `PartitionFilters` (vacía en A, con `mes_atencion` en B) y la cantidad de archivos o particiones leídas. Otras opciones válidas si esta no muestra diferencia: tamaño de archivos (muchos archivos chicos contra uno por partición), estrategia de join (broadcast contra sort-merge con `spark.sql.autoBroadcastJoinThreshold=-1`).

## Pasos

1. Rama propia: `git checkout -b fabian/optimizacion etapa2-olap`.
2. Generador de datos de rendimiento en `analitica/rendimiento/generar.py`: escribe un lote crudo sintético (formato de `esquemas.CRUDOS`) con `--citas N --meses M --semilla S`, y lo registra con `extraccion.registrar_lote_externo` en el entorno `rendimiento`. Declarar y justificar N (por ejemplo, 2 millones de citas en 36 meses: suficiente para que la lectura domine el tiempo en una laptop).
3. Cargarlo: `python -m etl.cli ciclo --entorno rendimiento`.
4. Script del experimento `analitica/rendimiento/medir.py`:
   - una sesión Spark nueva por corrida, o una corrida de calentamiento descartada antes de medir (decidir y explicar);
   - `spark.catalog.clearCache()` antes de cada corrida;
   - variante A y B intercaladas, 5 corridas cada una;
   - guardar en `analitica/rendimiento/resultados/` un CSV con variante, corrida, segundos, filas leídas (de las métricas del plan) y el resultado de la consulta;
   - verificar que A y B devuelven exactamente lo mismo.
5. Guardar los dos `EXPLAIN FORMATTED`.
6. Completar el informe de abajo. Agregar la fila CA8 de optimización en `pruebas.md`.

## Informe (completar)

### Condiciones

| | |
|---|---|
| Máquina | |
| Memoria asignada a Docker | |
| Spark | 3.5.3, local[2], driver 1g |
| Datos | N citas, M meses, semilla S |
| Archivos y tamaño en disco | |

### Resultados

| Variante | Corrida 1 | 2 | 3 | 4 | 5 | Mediana | Dispersión |
|---|---|---|---|---|---|---|---|
| A | | | | | | | |
| B | | | | | | | |

### Plan de ejecución

(lo relevante de cada `EXPLAIN FORMATTED` y qué cambió)

### Interpretación

Caché del sistema operativo y de Spark, calentamiento de la JVM, dispersión, qué parte de la mejora viene de la poda y qué no, cuándo no conviene.

### Limitaciones

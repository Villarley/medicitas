---
tags: [etapa2, rendimiento]
---

# Optimización medida (E2-12)

## Qué se optimizó

La consulta del indicador b (tasa de ausentismo, `analitica/sql/indicadores/b_tasa_ausentismo.sql`) para una clínica y un mes. Es la forma en que se usan los cuatro indicadores: siempre se filtran por clínica y periodo de atención.

| Variante | Consulta | Cambio |
|---|---|---|
| A (inicial) | `analitica/rendimiento/consultas/a_sin_poda.sql` | El periodo se filtra solo con `f.fecha BETWEEN desde AND hasta` a través de `dim_fecha`. |
| B | `analitica/rendimiento/consultas/b_con_poda.sql` | El mismo filtro más `h.mes_atencion BETWEEN substr(desde, 1, 7) AND substr(hasta, 1, 7)`. |

### El cuello de botella

`hechos_cita` está particionada por `mes_atencion`, pero en A el periodo llega a la tabla de hechos solo a través del join con `dim_fecha` (`fecha_sk = fecha_atencion_sk`). Spark no puede deducir de ese join qué particiones sirven: la poda dinámica de particiones (DPP) solo actúa cuando la clave del join es la columna de partición, y acá la clave es `fecha_atencion_sk`. El plan de A lo muestra: el `Scan parquet ... hechos_cita` usa `CatalogFileIndex` sobre la raíz de la tabla y no tiene `PartitionFilters`, así que lee los 36 meses para devolver uno.

### Por qué B devuelve exactamente lo mismo

`mes_atencion` y `fecha_atencion_sk` salen de la misma columna, `inicio_local` (la hora de inicio en la zona horaria de la clínica), en `etl/transformacion.py`. Para cualquier cita, `fecha_atencion` está en `[desde, hasta]` implica que su mes está en `[mes(desde), mes(hasta)]`, así que el predicado nuevo nunca excluye una fila que A incluiría; solo descarta particiones que A también terminaría descartando después del join. El script de medición lo comprueba en cada corrida: si una variante devuelve otras filas, termina con error.

## Cómo se reproduce

Todo corre dentro de `airflow-scheduler`, en el entorno `rendimiento` (archivos en `/data/pruebas/rendimiento`, bases `analitica_rendimiento` y `bi_rendimiento`), separado del warehouse de producción.

```
docker compose exec -e SPARK_ETL_MEMORIA=3g airflow-scheduler \
  python /opt/medicitas/rendimiento/generar.py --citas 2000000 --meses 36 --semilla 2026
docker compose exec -e SPARK_ETL_MEMORIA=3g airflow-scheduler \
  python -m etl.cli ciclo --entorno rendimiento
docker compose exec airflow-scheduler python /opt/medicitas/rendimiento/medir.py
```

- `generar.py` arma un lote crudo con el formato de la extracción y lo registra con el mismo protocolo (`.tmp`, manifiesto, renombrado). Las citas se generan en Spark desde `spark.range` y un hash del número de fila con la semilla, así que el conjunto es el mismo sin importar cuántos núcleos o particiones use Spark. Los 3 GB de driver solo se usan para generar y cargar; la medición usa la configuración normal de los jobs.
- La carga pasa por el ETL real (validación, dimensiones, particiones, publicación y verificación), no por un atajo.
- `medir.py` usa una sola sesión de Spark con la configuración de los jobs (`etl/spark.py`). Corre 3 rondas de calentamiento por variante que se descartan, y después 10 corridas por variante alternando el orden (A B, B A, ...). Antes de cada corrida hace `spark.catalog.clearCache()`. Toma el tiempo de `collect()`, que incluye planificar, listar particiones en el metastore, leer, hacer los joins y agregar. De cada corrida saca del plan ejecutado los archivos, particiones, bytes y filas que leyó el escaneo de `hechos_cita`.
- Resultados en `analitica/rendimiento/resultados/`: `corridas.csv`, `resumen.json`, `plan_A.txt` y `plan_B.txt` (`EXPLAIN FORMATTED`), `medicion.log`, y los logs de generación y carga. `primera_medicion/` es el primer intento, con una sola ronda de calentamiento (ver la interpretación).

## Condiciones

| | |
|---|---|
| Máquina | MacBook con Apple M4 (10 núcleos), 16 GB de RAM, macOS |
| Docker | Docker Desktop 29.7.2, VM con 8 GB y 10 CPU, Linux 6.12 aarch64 |
| Spark | 3.5.3, `local[2]`, driver de 1 GB, `spark.sql.shuffle.partitions=8`, AQE activo (valores por defecto de los jobs) |
| Metastore | Hive Metastore 3.1.3 sobre PostgreSQL 16 |
| Datos | 2.000.000 citas, 36 meses (2024-01 a 2026-12), semilla 2026, 6 clínicas (4 en Costa Rica, 2 en Bogotá), 8 profesionales y 5 servicios por clínica |
| Estados | Citas pasadas: 68 % atendida, 10 % ausente, 14 % cancelada, 6 % reprogramada, 2 % reservada. Futuras: 92 % reservada, 8 % cancelada |
| En disco | Lote crudo de 58 MB. `hechos_cita`: 51 MB en Parquet snappy, 36 particiones de un archivo cada una (unas 55.000 filas por partición) |
| Carga | 76 s de punta a punta (`ciclo` con 2.000.000 leídas, 2.000.000 válidas, 0 rechazadas, 2.000.000 aplicadas) |
| Consulta medida | Clínica `rend-01`, periodo 2025-06-01 a 2025-06-30 |

Por qué 2 millones: es unas 300 veces el OLTP sembrado (6.399 citas) y deja particiones mensuales de tamaño realista (unas 55.000 filas). Con una partición por mes cada archivo queda en 1,4 MB. Más volumen haría más visible la diferencia, pero alarga la carga en una laptop y no cambia la conclusión, porque lo que cambia la poda es la cantidad leída, que ya se mide directamente.

## Resultados

Resultado de las dos variantes, idéntico en las 26 ejecuciones: 908 ausentes sobre 7.059 citas con desenlace, tasa 0,1286, más los desgloses por profesional y servicio.

| | A (sin poda) | B (con poda) |
|---|---|---|
| Archivos leídos de `hechos_cita` | 36 | 1 |
| Particiones leídas | 36 | 1 |
| Bytes leídos | 51.845.706 (49,4 MB) | 1.424.343 (1,4 MB) |
| Filas que salen del escaneo | 2.000.000 | 54.700 |

Tiempos de `collect()` en segundos, 10 corridas por variante después de 3 de calentamiento:

| Corrida | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| A | 0,190 | 0,198 | 0,208 | 0,233 | 0,160 | 0,154 | 0,159 | 0,143 | 0,144 | 0,137 |
| B | 0,190 | 0,152 | 0,118 | 0,175 | 0,121 | 0,124 | 0,137 | 0,112 | 0,114 | 0,116 |

| | Mediana | Media | Desviación estándar | Mínimo | Máximo |
|---|---|---|---|---|---|
| A | 0,160 | 0,173 | 0,033 | 0,137 | 0,233 |
| B | 0,122 | 0,136 | 0,028 | 0,112 | 0,190 |

B es 1,31 veces más rápida en la mediana (un 24 % menos de tiempo). Comparando cada par de corridas de la misma ronda, B fue más rápida en 9 de 10 y empató en la primera.

### Plan de ejecución

Lo relevante de `plan_A.txt` y `plan_B.txt`:

```
A  (1) Scan parquet spark_catalog.analitica_rendimiento.hechos_cita
       Location: CatalogFileIndex [.../analitica_rendimiento.db/hechos_cita]
       (sin PartitionFilters)

B  (1) Scan parquet spark_catalog.analitica_rendimiento.hechos_cita
       Location: InMemoryFileIndex [.../hechos_cita/mes_atencion=2025-06/v_A20261205T071241]
       PartitionFilters: [isnotnull(mes_atencion), (mes_atencion >= 2025-06), (mes_atencion <= 2025-06)]
```

El resto del plan es igual en las dos: cuatro `BroadcastHashJoin` contra las dimensiones (todas chicas) y la agregación con `GROUPING SETS`. El cambio no toca la estrategia de join; solo cambia qué archivos entran al escaneo. En B el filtro se resuelve contra el metastore antes de leer y la ubicación que queda es directamente el directorio de la versión publicada de esa partición.

## Interpretación

**La poda funciona y la mejora es real, pero en este volumen el tiempo lo dominan costos fijos.** B lee 36 veces menos bytes y 36 veces menos filas, pero tarda solo un 24 % menos. La diferencia es que los 50 MB de A se leen y filtran en unos 40 ms con dos núcleos, mientras que unos 110 ms de cada consulta no dependen de cuánto se lee: analizar y optimizar la consulta, pedir al metastore las particiones y las ubicaciones de las cuatro dimensiones, armar y enviar los broadcasts, y lanzar los jobs. El mínimo de B (0,112 s) es una buena estimación de ese piso.

**Calentamiento.** La primera ejecución de A tardó 1,4 s y la de B 0,24 s: la primera consulta de la sesión carga clases, compila código (whole-stage codegen) y abre las conexiones al metastore. En el primer intento (`primera_medicion/`, una sola ronda de calentamiento) A seguía bajando corrida tras corrida (0,46, 0,29, 0,20, 0,18, 0,18 s) y la mediana daba 1,17 veces, con una desviación de 0,12 s en A. Por eso la medición final usa tres rondas de calentamiento y diez corridas, y alterna el orden para que ninguna variante se beneficie siempre de ir segunda.

**Cachés.** `clearCache()` vacía el caché de DataFrames de Spark, pero no el caché de páginas del sistema operativo de la VM: después del calentamiento los 51 MB están en memoria para las dos variantes, así que lo que se mide es el costo de procesar y no el del disco. Con lectura en frío, o con datos en almacenamiento remoto, la ventaja de leer 1,4 MB en vez de 49 MB sería mayor. Tampoco hay caché de resultados de Spark SQL; la de Superset (Redis) no participa porque la medición va directo a Spark.

**Dispersión.** Las desviaciones (unos 30 ms) son del mismo orden que la diferencia entre variantes, por eso se reporta la mediana y la comparación por pares. Las corridas 1 a 4 de las dos variantes son más lentas que las siguientes: la JVM sigue optimizando código después del calentamiento. Las 10 corridas alcanzan para ver la tendencia, pero no para afirmar el porcentaje exacto con precisión fina.

**Cuándo crece la mejora.** El costo de A crece con todo el historial y el de B solo con el periodo consultado. Con más meses, más citas por mes, archivos más grandes o lectura en frío, la proporción sube. Si se consulta un periodo largo (por ejemplo, un año entero) la poda ayuda menos, porque hay que leer esas particiones igual.

**Qué se adoptó.** El mismo predicado se agregó a las cuatro consultas de `analitica/sql/indicadores/`. Después del cambio pasan de nuevo `test_control.py` (los indicadores contra `esperado.json`, con un mes vacío y denominadores nulos) y `test_ca6_superset.py` (Superset contra Spark SQL). Las vistas que consume Superset (`bi.v_citas`) ya exponen `mes_atencion`.

## Limitaciones

- Una sola máquina, Spark en modo local con dos núcleos. En un clúster el costo de listar y abrir archivos remotos es mayor, y la poda pesaría más.
- No se puede vaciar el caché de páginas de la VM sin privilegios, así que no hay medición en frío.
- El tiempo medido es de `collect()` en el driver. No incluye el viaje por Spark Thrift Server ni Superset, que suman su propia latencia a las dos variantes por igual.
- El generador no crea reprogramaciones con `cita_origen_id`, ni duplicados, ni inválidos: eso ya lo cubre el conjunto de control, y para medir lectura no cambia nada.
- Solo se estudió la poda de particiones. Otras opciones (tamaño de archivos, estrategia de join) no se midieron.

## Relacionado

- [Modelo dimensional](modelo.md)
- [Indicadores](indicadores.md)
- [Pruebas de la Etapa 2](pruebas.md)
- [Inicio](../Inicio.md)

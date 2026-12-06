---
tags: [etapa2, superset]
---

# Indicadores (E2-9)

Las cuatro consultas están en `analitica/sql/indicadores/` y corren en Spark SQL sobre la estrella (`analitica.hechos_cita` con sus dimensiones). Parámetros: `${db}`, `${clinica}` (código), `${desde}` y `${hasta}` (fechas de atención en hora local, inclusivas). Cada una devuelve el total y los desgloses por profesional y por servicio (`GROUPING SETS`, columna `nivel`).

Todas cuentan citas (el grano del hecho), con su último estado confirmado.

| | Indicador | Fórmula | Qué representa | Limitaciones |
|---|---|---|---|---|
| a | Citas por estado | `count(*)` por estado | Cuántas citas del periodo terminaron (o siguen) en cada estado. `reprogramada` es un estado propio, no se suma a canceladas. | Una cita reprogramada cuenta como `reprogramada` y la nueva cuenta aparte con su estado, en el mes de su nueva fecha. |
| b | Tasa de ausentismo | ausentes / (atendidas + ausentes) | De las citas con desenlace, qué parte no se presentó | Las reservadas pasadas sin desenlace registrado no cuentan: si recepción olvida marcar ausentes, la tasa baja. |
| c | Tasa de cancelación | canceladas / (reservadas + atendidas + ausentes + canceladas) | Qué parte de las citas del periodo se canceló. Las de estado final `reprogramada` quedan fuera de numerador y denominador. | Las reservadas futuras entran en el denominador: un mes que todavía no pasa muestra una tasa que puede subir. |
| d | Anticipación promedio | promedio de (inicio - creación) en horas, sin reprogramadas | Con cuánto tiempo se reserva | Una cita nacida de reprogramar usa su propia fecha de creación (la de la reprogramación). Es un promedio: unas pocas reservas con meses de anticipación lo mueven mucho. |

Denominador cero: `nullif(..., 0)` hace que la división dé `NULL`, que Superset muestra como "Sin datos". Un periodo sin ninguna cita no tiene fila de total. Nunca aparece un 0 que no viene de los datos.

La ocupación de agenda no se calcula (lo excluye el enunciado: necesita un modelo de capacidad).

## Superset

Conexión `MediCitas Warehouse` (`hive://superset@spark-thrift:10000/bi`): Superset habla con Spark SQL por el Thrift Server, nunca con el OLTP ni con los metadatos en PostgreSQL.

Dataset `bi.v_citas`: una fila por cita, unida con sus dimensiones, con columnas auxiliares `n_<estado>` (1 o 0). Métricas guardadas en el dataset (`analitica/docker/superset/init_superset.py`):

| Métrica | Expresión |
|---|---|
| tasa_ausentismo | `SUM(n_ausente) / NULLIF(SUM(n_atendida) + SUM(n_ausente), 0)` |
| tasa_cancelacion | `SUM(n_cancelada) / NULLIF(SUM(n_reservada) + SUM(n_atendida) + SUM(n_ausente) + SUM(n_cancelada), 0)` |
| anticipacion_promedio_horas | `AVG(CASE WHEN estado <> 'reprogramada' THEN anticipacion_horas END)` |
| citas, reservadas, atendidas, ausentes, canceladas, reprogramadas | `COUNT(*)` y `SUM(n_<estado>)` |

Son las mismas fórmulas escritas de forma independiente a los `.sql`. `test_ca6_superset.py` compara las dos por clínica y mes, incluido un mes vacío.

Dashboard `medicitas-indicadores` (http://localhost:8088/superset/dashboard/medicitas-indicadores/):

| Gráfico | Tipo |
|---|---|
| Última carga completada | tabla por clínica, hora local |
| a) Citas por estado y mes | barras apiladas |
| a) Citas por estado (tabla) | tabla con totales |
| b) Tasa de ausentismo / Ausentismo por profesional | número + tabla |
| c) Tasa de cancelación / Cancelación por servicio | número + tabla |
| d) Anticipación promedio / por profesional y servicio | número + tabla |

Filtros: clínica, mes de atención, profesional, servicio.

## Actualización y caché

No se promete tiempo real. El dashboard muestra cuándo terminó la última carga (`bi.v_ultima_carga`).

Superset guarda resultados en `superset-redis` (base 1), con expiración de una hora. La publicación vacía esa caché al bloquear la capa y otra vez al liberarla (`analitica/etl/cache_superset.py`). Entonces:

1. durante la publicación no hay entradas en caché y las consultas al warehouse fallan por la bandera: no se sirve nada parcial;
2. después de publicar, la primera consulta de cada gráfico va al warehouse y trae la carga nueva;
3. si el vaciado fallara (Redis caído), la expiración de una hora acota cuánto puede durar un resultado viejo, y el gráfico de última carga lo deja a la vista.

La clave de caché de Superset incluye las cláusulas RLS del usuario, así que dos clínicas nunca comparten una entrada (`test_ca7_aislamiento.py::test_la_cache_no_cruza_clinicas`).

`test_ca2_recorrido.py` reserva y cancela por la API, corre el DAG y verifica que el conteo que ve la clínica en Superset cambia después de cada lote.

Exportación de datasets, gráficos, dashboard y conexión: `analitica/superset/export/` (`make exportar-superset`). La fuente de verdad es `init_superset.py`, que los crea al arrancar.

## Relacionado

- [Modelo dimensional](modelo.md)
- [Publicación recuperable](publicacion.md)
- [Seguridad de la capa analítica](seguridad.md)
- [Optimización medida](optimizacion.md)
- [Conjunto de control](../../analitica/datos/control/README.md)
- [Caché de disponibilidad](../etapa1/cache.md)
- [Inicio](../Inicio.md)

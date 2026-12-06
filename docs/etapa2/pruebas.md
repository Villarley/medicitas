---
tags: [etapa2, pruebas]
---

# Pruebas de la Etapa 2 y matriz requisito, prueba, evidencia

## Cómo se corren

Con la pila arriba y la carga inicial hecha (`make arrancar && make carga-inicial`):

```
make pruebas              # Etapa 1 (go test) + Etapa 2 (pytest) + CA1
make control              # solo el conjunto de control
make prueba-ca1           # reinicio de metastore, Thrift y Superset
```

Las pruebas de la Etapa 2 corren dentro de `airflow-scheduler` (tiene Spark, PyHive, psycopg y la red de Compose). Las que necesitan su propio warehouse usan entornos aparte (`/data/pruebas/<nombre>`, bases `analitica_<nombre>`), así no ensucian el de producción. La salida queda en `analitica/evidencia/`.

Duración aproximada en una máquina de 2 vCPU: control 6 min, CA4 6 min, CA2 8 min, CA6 y CA7 1 min, CA1 1 min. Casi todo es arranque de JVM.

## Conjunto de control

`analitica/datos/control/lote_01.json` a `lote_03.json`. Tres clínicas (dos en Costa Rica, una en Bogotá para probar zona horaria), cuatro profesionales, cuatro servicios, tres especialidades más Pediatría. Contiene los cinco estados, una reprogramación, un duplicado exacto, una versión atrasada, una versión repetida, seis inválidos (estado inexistente, id nulo, rango invertido, profesional inexistente, versión 0, fecha ilegible), un cambio de especialidad (SCD2) y una cita a las 21:00 del 31 de octubre en Costa Rica (octubre en hora local, noviembre en UTC).

Los resultados esperados (`esperado.json`) se calcularon a mano a partir de los JSON, no corriendo el pipeline. El detalle del cálculo está en [conjunto de control](../../analitica/datos/control/README.md).

## Conjunto de rendimiento

`analitica/rendimiento/generar.py`, con volumen, meses, clínicas y semilla por parámetro. El usado en E2-12: 2.000.000 citas, 36 meses, 6 clínicas, semilla 2026 (justificación en [optimizacion.md](optimizacion.md)).

## Matriz

| CA | Prueba | Requisitos | Preparación | Resultado esperado | Evidencia |
|---|---|---|---|---|---|
| CA1 | `ca1_reinicio.sh` + `test_ca1_reinicio.py` | E2-7, E2-11 | Pila con datos. Conteos antes; reinicio de metastore, Thrift y Superset | Tablas registradas, mismos conteos desde una sesión nueva, dashboard y datos en Superset | `evidencia/prueba-ca1.txt` |
| CA1 | Instalación limpia (manual, documentada) | E2-11 | `make limpiar && make arrancar && make carga-inicial` | Todo arriba sin clics, carga inicial y DAG funcionan | `evidencia/instalacion-limpia.txt` |
| CA2 | `test_ca2_recorrido.py::test_crear_y_cancelar_llega_al_warehouse_y_a_superset` | E2-1, E2-2, E2-6, E2-8, E2-9 | Reserva y cancela por la API como recepción; DAG por la API de Airflow | Hecho reservada v1, luego cancelada v2, una sola fila; Superset de la clínica refleja cada lote | `evidencia/pruebas-etapa2.txt` |
| CA2 | `test_ca2_recorrido.py::test_reprogramacion_concilia_identidades` | E2-1, E2-8 | Reserva y reprograma por la API | Original `reprogramada`; la nueva con `cita_origen_id` = original y `es_reprogramacion` | idem |
| CA2 | `test_ca2_recorrido.py::test_dag_sin_cambios_omite_los_pasos_siguientes` | E2-6 | DAG sin cambios en el OLTP | transformar, validar y publicar en `skipped`, el DAG en success | idem |
| CA3 | `test_control.py::test_repetir_lote` | E2-5, E2-8 | Control cargado; se marcan CTRL_01 y CTRL_02 como pendientes y se aplican otra vez | Hechos, dimensiones (claves) e indicadores idénticos | idem |
| CA3 | `test_control.py::test_reprocesar_periodo` | E2-6, E2-8 | Reprocesar 2026-09 a 2026-12 desde los lotes | Hechos idénticos | idem |
| CA4 | `test_ca4_recuperacion.py::test_extraccion_interrumpida_no_deja_lote_listo` | E2-2, E2-3 | Corte del proceso al escribir el lote | `.tmp` sin manifiesto, checkpoint sin mover; el reintento trae exactamente las citas del OLTP hasta el corte | idem |
| CA4 | `::test_falla_antes_del_checkpoint_se_relee_sin_duplicar` | E2-3, E2-5 | Corte entre el lote completo y el checkpoint; luego corte en la transformación | Lote releído, nada publicado tras la falla, al final una fila por cita y la cita cambiada con su estado nuevo | idem |
| CA4 | `::test_publicacion_interrumpida_bloquea_y_se_completa` | E2-8 | Corte tras publicar la primera partición | Bandera `publicando`, la vista de Superset falla, `recuperar` completa, ninguna cita desaparece | idem |
| CA4 | `::test_publicacion_interrumpida_sin_archivos_se_revierte` | E2-8 | Igual, y se borra un directorio pendiente | `recuperar` revierte al estado exacto anterior; lotes pendientes; el ciclo siguiente aplica | idem |
| CA4 | `::test_corte_espera_transacciones_en_curso_y_no_deja_huecos` | E2-2 | Transacción abierta sobre `cita` mientras se pide el corte | El corte espera, incluye la escritura; una escritura posterior queda por encima del corte | idem |
| CA5 | `test_control.py::test_cuarentena_y_orden` | E2-5 | Control | Cada inválido y descarte con su motivo por lote; la cita 9 sigue atendida v2 | idem |
| CA5 | `test_control.py::test_hechos_finales` | E2-7, E2-8 | Control | Estado, mes (hora local) y versión de las 15 citas | idem |
| CA6 | `test_control.py::test_indicadores_spark_sql` | E2-9 | Control | Los cuatro indicadores igual a `esperado.json`, con un mes vacío y denominadores nulos | idem |
| CA6 | `test_control.py::test_desglose_por_profesional` | E2-9 | Control | Ausentismo por profesional | idem |
| CA6 | `test_ca6_superset.py` | E2-9 | Producción | Métricas de Superset = consultas Spark SQL, por clínica y mes, y mes vacío sin datos | idem |
| CA6 | Inspección visual del dashboard | E2-9 | Producción | Cuatro indicadores, filtros, última carga | `evidencia/dashboard-*.png` |
| CA7 | `test_ca7_aislamiento.py` (6 pruebas) | E2-10 | Cuentas `admin.<clinica>` | Ver [seguridad.md](seguridad.md) | `evidencia/pruebas-etapa2.txt` |
| CA8 | `go test ./...` en el contenedor de la API | Etapa 1 | Pila arriba | Pasan carrera, deadlock, identidad, aislamiento y el resto | `evidencia/pruebas-etapa1.txt` |
| CA8 | `rendimiento/medir.py` | E2-12 | Conjunto de rendimiento cargado con el ETL ([optimizacion.md](optimizacion.md)) | 3 calentamientos y 10 corridas por variante, mismo resultado en todas, B lee una sola partición | `rendimiento/resultados/` (A 0,160 s, B 0,122 s de mediana; 36 contra 1 archivo) |
| SCD2 | `test_control.py::test_scd2_asociacion_historica` | módulo SCD2 | Control con cambio de especialidad | Dos versiones sin solape; citas antes y después con su especialidad | `evidencia/pruebas-etapa2.txt` |

La independencia del resultado esperado: en el control lo calculamos a mano; en CA6 de Superset comparamos contra otra implementación (los `.sql`), que a su vez está verificada contra el control; en CA2 y CA4 lo esperado sale del OLTP (conteos hasta el corte, estado devuelto por la API), no del warehouse.

## Relacionado

- [Conjunto de control](../../analitica/datos/control/README.md)
- [Extracción por lotes](extraccion.md)
- [Transformación y DAG](etl-y-dag.md)
- [Publicación recuperable](publicacion.md)
- [Indicadores](indicadores.md)
- [Seguridad de la capa analítica](seguridad.md)
- [Optimización medida](optimizacion.md)
- [Pruebas de la Etapa 1](../etapa1/pruebas.md)
- [Inicio](../Inicio.md)

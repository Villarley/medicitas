# analitica/: Capa analítica (Etapa 2)

Contexto general en [../CLAUDE.md](../CLAUDE.md); arquitectura y conexiones en [../docs/ARQUITECTURA.md](../docs/ARQUITECTURA.md); detalle de cada parte en `../docs/etapa2/`.

## Carpetas

| Carpeta | Qué hay | Documento |
|---|---|---|
| `etl/` | Paquete Python con los jobs PySpark. Punto de entrada: `python -m etl.cli <comando>` | [docs/etapa2/etl-y-dag.md](../docs/etapa2/etl-y-dag.md) |
| `dags/` | DAG `medicitas_etl` | [docs/etapa2/etl-y-dag.md](../docs/etapa2/etl-y-dag.md) |
| `sql/indicadores/` | Los cuatro indicadores en Spark SQL, con `${db}`, `${clinica}`, `${desde}`, `${hasta}` | [docs/etapa2/indicadores.md](../docs/etapa2/indicadores.md) |
| `docker/` | Imágenes y arranque de Hive Metastore, Airflow, Superset y la base de metadatos | [docs/etapa2/arquitectura.md](../docs/etapa2/arquitectura.md) |
| `docker/superset/init_superset.py` | Crea conexión, datasets, métricas, gráficos, dashboard, roles, cuentas y RLS | [docs/etapa2/indicadores.md](../docs/etapa2/indicadores.md), [docs/etapa2/seguridad.md](../docs/etapa2/seguridad.md) |
| `datos/control/` | Conjunto de control y `esperado.json` calculado a mano | [datos/control/README.md](datos/control/README.md) |
| `pruebas/` | Pruebas CA1 a CA7 (pytest, corren en `airflow-scheduler`) | [docs/etapa2/pruebas.md](../docs/etapa2/pruebas.md) |
| `superset/export/` | Exportación de Superset (evidencia; la fuente es `init_superset.py`) | |
| `evidencia/` | Salidas de pruebas y capturas | [docs/etapa2/pruebas.md](../docs/etapa2/pruebas.md) |

## Módulos de `etl/`

| Módulo | Responsabilidad |
|---|---|
| `config.py` | Entornos (`produccion` en `/data`; pruebas en `/data/pruebas/<nombre>` con bases `analitica_<nombre>`) |
| `esquemas.py` | Todos los esquemas explícitos (crudo y warehouse) |
| `extraccion.py`, `lotes.py` | Corte, checkpoint, lote `.tmp` → renombrado, manifiesto |
| `transformacion.py` | Validación, cuarentena, deduplicación por versión, particiones afectadas → staging |
| `dimensiones.py` | Claves sustitutas estables y SCD2 de profesional |
| `calidad.py` | Reglas de integridad antes de publicar |
| `publicacion.py` | Diario, bandera `ctl_estado_capa`, `SET LOCATION`, recuperación |
| `verificacion.py` | Verificación por Spark Thrift Server (PyHive) |
| `catalogo.py` | DDL del catálogo y vistas de `bi` con la compuerta `assert_true` |
| `cache_superset.py` | Vaciado de la caché de resultados de Superset |
| `control_set.py` | Carga del conjunto de control |
| `archivos.py` | Escritura atómica de JSON y puntos de falla para CA4 (`MEDICITAS_FALLA`) |

## Reglas

- La carpeta se monta en `/opt/medicitas` dentro de los contenedores de Airflow: un cambio en `etl/` o `dags/` se ve sin reconstruir la imagen. `docker/superset/` sí requiere `docker compose build superset`.
- Probar en un entorno de prueba, no en producción: `python -m etl.cli ciclo --entorno <nombre>`.
- Las invariantes que no se pueden romper están en [docs/etapa2/publicacion.md](../docs/etapa2/publicacion.md) (sección "La pregunta de la defensa"). Si un cambio las toca, correr `make control` y `test_ca4_recuperacion.py`.

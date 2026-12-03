# MediCitas · comandos de la Etapa 2 (también sirven para la Etapa 1).

SHELL := /bin/bash
.SHELLFLAGS := -o pipefail -c
# Requisito: Docker con Compose. Todo corre dentro de los contenedores.

DC  = docker compose
ETL = $(DC) exec -T airflow-scheduler python -m etl.cli
PYT = $(DC) exec -T airflow-scheduler pytest -v -p no:cacheprovider

.PHONY: arrancar carga-inicial incremental dag reprocesar recuperar estado control \
        pruebas pruebas-etapa1 pruebas-etapa2 prueba-ca1 exportar-superset limpiar limpiar-analitica

## Levanta y configura toda la pila (OLTP + capa analítica).
arrancar:
	test -f .env || cp .env.example .env
	$(DC) up --build -d

## Carga histórica: primer lote con checkpoint 0, transformación y publicación.
carga-inicial:
	$(ETL) ciclo --modo inicial

## Un ciclo incremental a mano (sin pasar por Airflow).
incremental:
	$(ETL) ciclo --modo incremental

## Dispara el DAG en Airflow (lo despausa si hace falta).
dag:
	$(DC) exec -T airflow-scheduler airflow dags unpause medicitas_etl
	$(DC) exec -T airflow-scheduler airflow dags trigger medicitas_etl --conf '{"modo": "incremental"}'

## Reprocesa un periodo sin tocar código: make reprocesar DESDE=2026-10 HASTA=2026-11
reprocesar:
	$(DC) exec -T airflow-scheduler airflow dags unpause medicitas_etl
	$(DC) exec -T airflow-scheduler airflow dags trigger medicitas_etl \
	  --conf '{"modo": "reprocesar", "desde_mes": "$(DESDE)", "hasta_mes": "$(HASTA)"}'

## Completa o revierte una publicación que quedó a medias.
recuperar:
	$(ETL) recuperar

## Checkpoint, lotes pendientes e incompletos.
estado:
	$(ETL) estado

## Corre el conjunto de control en su propio entorno (analitica_control).
control:
	$(PYT) /opt/medicitas/pruebas/test_control.py

## Todas las pruebas: Etapa 1 (regresión) y Etapa 2.
pruebas: pruebas-etapa1 pruebas-etapa2 prueba-ca1

pruebas-etapa1:
	$(DC) exec -T api go test -count=1 -v ./... 2>&1 | tee analitica/evidencia/pruebas-etapa1.txt

pruebas-etapa2:
	$(PYT) /opt/medicitas/pruebas/test_control.py /opt/medicitas/pruebas/test_ca4_recuperacion.py \
	  /opt/medicitas/pruebas/test_ca2_recorrido.py /opt/medicitas/pruebas/test_ca6_superset.py \
	  /opt/medicitas/pruebas/test_ca7_aislamiento.py 2>&1 | tee analitica/evidencia/pruebas-etapa2.txt

prueba-ca1:
	./analitica/pruebas/ca1_reinicio.sh 2>&1 | tee analitica/evidencia/prueba-ca1.txt

## Exporta dashboard, gráficos, datasets y conexión de Superset a analitica/superset/export.
exportar-superset:
	$(DC) exec -T airflow-scheduler python /opt/medicitas/superset/exportar.py

## Borra todo (OLTP, warehouse, metadatos). La próxima vez arranca de cero.
limpiar:
	$(DC) down -v

## Borra solo la capa analítica (el OLTP se queda).
limpiar-analitica:
	$(DC) rm -sf hive-metastore spark-thrift airflow-init airflow-scheduler airflow-webserver superset superset-redis analitica-db datos-permisos
	docker volume rm -f medicitas_datos_analitica medicitas_analitica_pgdata medicitas_superset_redis

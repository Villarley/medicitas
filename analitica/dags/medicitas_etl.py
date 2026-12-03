"""DAG del ETL de MediCitas (E2-6).

recuperar_publicacion > extraer > transformar > validar > publicar > verificar

 - Cada tarea es un proceso aparte (python -m etl.cli ...) con Spark en modo
   local. Si una falla, sale con código distinto de 0, Airflow la marca como
   fallida y las siguientes quedan en upstream_failed: nada aparenta éxito.
 - transformar sale con 99 cuando no hay lotes pendientes; Airflow omite los
   pasos siguientes (skip), no los da por hechos.
 - max_active_runs=1: nunca hay dos publicaciones a la vez.
 - Parámetros (Trigger DAG w/ config):
     modo:       incremental | inicial | reprocesar
     desde_mes / hasta_mes: periodo a reprocesar (AAAA-MM), solo con modo=reprocesar
   Reprocesar un periodo no requiere tocar el código.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone

from airflow import DAG
from airflow.models.param import Param
from airflow.operators.bash import BashOperator

CLI = "cd /opt/medicitas && python -m etl.cli"
APLICACION = "{{ ti.xcom_pull(task_ids='id_aplicacion') }}"


def _id_aplicacion(run_id: str, **_):
    limpio = re.sub(r"[^0-9A-Za-z]", "", run_id)[:40]
    return f"A{limpio}"


def _registrar_falla(context):
    """Deja constancia de una ejecución fallida en el volumen, junto a las exitosas."""
    ti = context["task_instance"]
    raiz = os.environ.get("DATA_ROOT", "/data")
    ruta = os.path.join(raiz, "control", "ejecuciones", "fallidas")
    os.makedirs(ruta, exist_ok=True)
    datos = {
        "dag_run": context["run_id"], "tarea": ti.task_id, "intento": ti.try_number,
        "estado": "fallida", "registrado_en": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "log": ti.log_url,
    }
    nombre = re.sub(r"[^0-9A-Za-z_]", "", f"{context['run_id']}_{ti.task_id}_{ti.try_number}")
    with open(os.path.join(ruta, f"{nombre}.json"), "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)


default_args = {
    "owner": "medicitas",
    "retries": 2,
    "retry_delay": timedelta(seconds=30),
    "on_failure_callback": _registrar_falla,
    "execution_timeout": timedelta(minutes=30),
}

with DAG(
    dag_id="medicitas_etl",
    description="OLTP MediCitas -> lotes crudos -> Spark -> warehouse Parquet (Hive Metastore)",
    start_date=datetime(2026, 11, 1, tzinfo=timezone.utc),
    schedule="@hourly",
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    tags=["medicitas", "etapa2"],
    params={
        "modo": Param("incremental", enum=["incremental", "inicial", "reprocesar"]),
        "desde_mes": Param("", type="string", description="AAAA-MM, solo para reprocesar"),
        "hasta_mes": Param("", type="string", description="AAAA-MM, solo para reprocesar"),
    },
    render_template_as_native_obj=False,
) as dag:
    from airflow.operators.python import PythonOperator

    id_aplicacion = PythonOperator(task_id="id_aplicacion", python_callable=_id_aplicacion,
                                   op_kwargs={"run_id": "{{ run_id }}"})

    recuperar = BashOperator(task_id="recuperar_publicacion", bash_command=f"{CLI} recuperar")

    extraer = BashOperator(
        task_id="extraer",
        bash_command=(f"if [ '{{{{ params.modo }}}}' = 'reprocesar' ]; then echo 'reprocesar: sin extracción'; "
                      f"else {CLI} extraer --modo {{{{ params.modo }}}}; fi"),
    )

    rango = ("{% if params.modo == 'reprocesar' %} --desde-mes {{ params.desde_mes }} "
             "--hasta-mes {{ params.hasta_mes }}{% endif %}")
    transformar = BashOperator(
        task_id="transformar",
        bash_command=f"{CLI} transformar --aplicacion {APLICACION} --modo {{{{ params.modo }}}}{rango}",
        skip_on_exit_code=99,
    )
    validar = BashOperator(task_id="validar", bash_command=f"{CLI} validar --aplicacion {APLICACION}")
    publicar = BashOperator(
        task_id="publicar",
        bash_command=f"{CLI} publicar --aplicacion {APLICACION} --modo {{{{ params.modo }}}}",
        # Reintentar una publicación a medias primero la recupera (publicar llama a recuperar).
    )
    verificar = BashOperator(task_id="verificar", bash_command=f"{CLI} verificar --aplicacion {APLICACION}")

    id_aplicacion >> recuperar >> extraer >> transformar >> validar >> publicar >> verificar

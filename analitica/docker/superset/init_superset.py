"""Configura Superset desde código (E2-9, E2-10, E2-11). Idempotente.

Crea o actualiza:
 - la conexión al warehouse (Spark Thrift Server, base bi);
 - los datasets bi.v_citas y bi.v_ultima_carga con sus métricas;
 - los gráficos de los cuatro indicadores y la última carga;
 - el dashboard con filtros de clínica, periodo, profesional y servicio;
 - un rol y una cuenta por clínica con permisos de solo lectura y una regla
   RLS por clínica sobre los dos datasets.

Las cuentas de clínica no reciben SQL Lab, ni acceso a la base, ni permisos de
escritura sobre gráficos, datasets, reglas o conexiones. El admin (evaluador)
se crea en arrancar.sh.
"""
from __future__ import annotations

import json
import os
import time

from superset.app import create_app

app = create_app()

CONEXION = "MediCitas Warehouse"
URI = os.environ.get("SUPERSET_WAREHOUSE_URI", "hive://superset@spark-thrift:10000/bi")
DASHBOARD_SLUG = "medicitas-indicadores"
CLINICAS = [c.strip() for c in os.environ.get(
    "SUPERSET_CLINICAS", "central-cartago,san-pedro,bella-vista").split(",") if c.strip()]

# Permisos de un administrador de clínica: ver el dashboard y los datos de sus
# gráficos, usar los filtros del dashboard. Nada más.
PERMISOS_CLINICA = [
    ("can_read", "Dashboard"), ("can_read", "Chart"), ("can_read", "Dataset"),
    ("can_dashboard", "Superset"), ("can_explore_json", "Superset"), ("can_log", "Superset"),
    ("can_read", "DashboardFilterStateRestApi"), ("can_write", "DashboardFilterStateRestApi"),
    ("can_read", "DashboardPermalinkRestApi"), ("can_write", "DashboardPermalinkRestApi"),
    ("can_time_range", "Api"), ("can_query_form_data", "Api"), ("can_query", "Api"),
    ("can_get", "MenuApi"), ("can_recent_activity", "Log"), ("can_userinfo", "UserDBModelView"),
    ("can_view_chart_as_table", "Dashboard"), ("can_read", "AvailableDomains"),
    ("can_list", "AsyncEventsRestApi"), ("menu_access", "Dashboards"), ("menu_access", "Home"),
]

METRICAS = {
    # nombre: (expresión, formato, título)
    "citas": ("COUNT(*)", ",d", "Citas"),
    "reservadas": ("SUM(n_reservada)", ",d", "Reservadas"),
    "atendidas": ("SUM(n_atendida)", ",d", "Atendidas"),
    "ausentes": ("SUM(n_ausente)", ",d", "Ausentes"),
    "canceladas": ("SUM(n_cancelada)", ",d", "Canceladas"),
    "reprogramadas": ("SUM(n_reprogramada)", ",d", "Reprogramadas"),
    # b) ausentes / (atendidas + ausentes). Denominador 0 -> NULL ("Sin datos").
    "tasa_ausentismo": ("SUM(n_ausente) / NULLIF(SUM(n_atendida) + SUM(n_ausente), 0)", ".1%",
                        "Tasa de ausentismo"),
    # c) canceladas / (reservadas + atendidas + ausentes + canceladas); reprogramadas fuera.
    "tasa_cancelacion": ("SUM(n_cancelada) / NULLIF(SUM(n_reservada) + SUM(n_atendida) + SUM(n_ausente) "
                         "+ SUM(n_cancelada), 0)", ".1%", "Tasa de cancelación"),
    # d) promedio de horas entre creación y atención, sin reprogramadas.
    "anticipacion_promedio_horas": ("AVG(CASE WHEN estado <> 'reprogramada' THEN anticipacion_horas END)",
                                    ",.1f", "Anticipación promedio (horas)"),
}

TITULOS_COLUMNAS = {
    "clinica_codigo": "Código de clínica", "clinica": "Clínica", "profesional": "Profesional",
    "especialidad_profesional": "Especialidad del profesional", "servicio": "Servicio",
    "especialidad_servicio": "Especialidad del servicio", "fecha_atencion": "Fecha de atención",
    "mes_atencion": "Mes de atención", "anio_atencion": "Año de atención", "fecha_creacion": "Fecha de creación",
    "estado": "Estado", "anticipacion_horas": "Anticipación (horas)", "ultima_carga_local": "Última carga (hora local)",
    "ultima_carga_utc": "Última carga (UTC)", "aplicacion_id": "Aplicación",
}


def _esperar_warehouse(database, intentos=30):
    for i in range(intentos):
        try:
            with database.get_sqla_engine() as engine:
                engine.execute("SELECT 1").fetchall()
            return
        except Exception as e:  # noqa: BLE001
            print(f"Esperando Spark Thrift Server ({i + 1}/{intentos}): {e}")
            time.sleep(5)
    raise RuntimeError("Spark Thrift Server no respondió")


def main() -> None:
    from superset import db, security_manager as sm
    from superset.connectors.sqla.models import RowLevelSecurityFilter, SqlaTable, SqlMetric
    from superset.models.core import Database
    from superset.models.dashboard import Dashboard
    from superset.models.slice import Slice

    # ---- Conexión ----
    database = db.session.query(Database).filter_by(database_name=CONEXION).one_or_none()
    if database is None:
        database = Database(database_name=CONEXION)
        db.session.add(database)
    database.set_sqlalchemy_uri(URI)
    database.expose_in_sqllab = True       # solo el admin tiene SQL Lab
    database.allow_dml = False
    database.allow_file_upload = False
    database.extra = json.dumps({"engine_params": {"connect_args": {}}, "allows_virtual_table_explore": False})
    db.session.commit()
    _esperar_warehouse(database)

    # ---- Datasets ----
    def dataset(nombre: str, dttm: str | None) -> SqlaTable:
        t = db.session.query(SqlaTable).filter_by(table_name=nombre, schema="bi", database_id=database.id).one_or_none()
        if t is None:
            t = SqlaTable(table_name=nombre, schema="bi", database=database)
            db.session.add(t)
            db.session.flush()
        t.fetch_metadata()
        for c in t.columns:
            c.verbose_name = TITULOS_COLUMNAS.get(c.column_name, c.verbose_name)
            c.is_dttm = c.column_name in ("fecha_atencion", "fecha_creacion", "ultima_carga_local", "ultima_carga_utc")
            c.filterable = True
            c.groupby = True
        t.main_dttm_col = dttm
        # Sin caché propia del dataset: rige DATA_CACHE_CONFIG, que el ETL invalida.
        t.cache_timeout = None
        return t

    citas = dataset("v_citas", "fecha_atencion")
    for nombre, (expr, fmt, titulo) in METRICAS.items():
        m = next((m for m in citas.metrics if m.metric_name == nombre), None)
        if m is None:
            m = SqlMetric(metric_name=nombre, table=citas)
            citas.metrics.append(m)
        m.expression, m.d3format, m.verbose_name = expr, fmt, titulo
    carga = dataset("v_ultima_carga", "ultima_carga_local")
    db.session.commit()

    # ---- Gráficos ----
    def grafico(nombre: str, viz: str, ds: SqlaTable, **params) -> Slice:
        s = db.session.query(Slice).filter_by(slice_name=nombre).one_or_none()
        if s is None:
            s = Slice(slice_name=nombre, datasource_type="table", datasource_id=ds.id, viz_type=viz)
            db.session.add(s)
        base = {"datasource": f"{ds.id}__table", "viz_type": viz, "adhoc_filters": [], "row_limit": 10000}
        base.update(params)
        s.viz_type, s.datasource_type, s.datasource_id = viz, "table", ds.id
        s.datasource_name = ds.table_name
        s.params = json.dumps(base, ensure_ascii=False)
        s.cache_timeout = None
        return s

    g_estado = grafico(
        "a) Citas por estado y mes", "echarts_timeseries_bar", citas,
        x_axis="mes_atencion", metrics=["citas"], groupby=["estado"], stack="Stack", show_legend=True,
        x_axis_title="Mes de atención", y_axis_title="Citas", show_value=True, x_axis_sort_asc=True,
        orientation="vertical", truncate_metric=True)
    g_estado_tabla = grafico(
        "a) Citas por estado (tabla)", "table", citas, query_mode="aggregate", groupby=["mes_atencion"],
        metrics=["reservadas", "atendidas", "ausentes", "canceladas", "reprogramadas", "citas"],
        show_totals=True, order_desc=False)
    g_aus = grafico("b) Tasa de ausentismo", "big_number_total", citas, metric="tasa_ausentismo",
                    subheader="ausentes / (atendidas + ausentes)", y_axis_format=".1%")
    g_aus_prof = grafico(
        "b) Ausentismo por profesional", "table", citas, query_mode="aggregate", groupby=["profesional"],
        metrics=["atendidas", "ausentes", "tasa_ausentismo"], show_totals=True,
        timeseries_limit_metric="tasa_ausentismo", order_desc=True)
    g_can = grafico("c) Tasa de cancelación", "big_number_total", citas, metric="tasa_cancelacion",
                    subheader="canceladas / (reservadas + atendidas + ausentes + canceladas)", y_axis_format=".1%")
    g_can_srv = grafico(
        "c) Cancelación por servicio", "table", citas, query_mode="aggregate", groupby=["servicio"],
        metrics=["reservadas", "atendidas", "ausentes", "canceladas", "tasa_cancelacion"], show_totals=True,
        timeseries_limit_metric="tasa_cancelacion", order_desc=True)
    g_ant = grafico("d) Anticipación promedio (horas)", "big_number_total", citas,
                    metric="anticipacion_promedio_horas", subheader="sin reprogramadas", y_axis_format=",.1f")
    g_ant_prof = grafico(
        "d) Anticipación por profesional y servicio", "table", citas, query_mode="aggregate",
        groupby=["profesional", "servicio"], metrics=["anticipacion_promedio_horas", "citas"], show_totals=True,
        timeseries_limit_metric="anticipacion_promedio_horas", order_desc=True)
    g_carga = grafico("Última carga completada", "table", carga, query_mode="raw",
                      all_columns=["clinica", "ultima_carga_local", "aplicacion_id"], order_by_cols=[])
    db.session.commit()

    graficos = [g_carga, g_estado, g_estado_tabla, g_aus, g_aus_prof, g_can, g_can_srv, g_ant, g_ant_prof]

    # ---- Dashboard ----
    dash = db.session.query(Dashboard).filter_by(slug=DASHBOARD_SLUG).one_or_none()
    if dash is None:
        dash = Dashboard(slug=DASHBOARD_SLUG)
        db.session.add(dash)
    dash.dashboard_title = "MediCitas · Indicadores de citas"
    dash.slices = graficos
    dash.published = True
    filas = [[g_carga], [g_estado, g_estado_tabla], [g_aus, g_aus_prof], [g_can, g_can_srv], [g_ant, g_ant_prof]]
    dash.position_json = json.dumps(_posiciones(filas))
    dash.json_metadata = json.dumps(_metadatos(citas, carga, graficos), ensure_ascii=False)
    db.session.commit()

    # ---- Roles, cuentas y RLS por clínica ----
    clave = os.environ["SUPERSET_CLAVE_CLINICAS"]
    permisos = []
    for p, v in PERMISOS_CLINICA:
        pv = sm.find_permission_view_menu(p, v)
        if pv is None:
            print(f"ADVERTENCIA: permiso inexistente {p} on {v}")
        else:
            permisos.append(pv)
    for tabla in (citas, carga):
        permisos.append(sm.find_permission_view_menu("datasource_access", tabla.perm))

    roles = []
    for codigo in CLINICAS:
        nombre_rol = f"clinica_{codigo}"
        rol = sm.find_role(nombre_rol) or sm.add_role(nombre_rol)
        rol.permissions = list(permisos)
        roles.append(rol)
        usuario = sm.find_user(username=f"admin.{codigo}")
        if usuario is None:
            usuario = sm.add_user(f"admin.{codigo}", "Admin", codigo, f"admin.{codigo}@medicitas.local", [rol],
                                  password=clave)
        else:
            usuario.roles = [rol]
        regla = db.session.query(RowLevelSecurityFilter).filter_by(name=f"rls_{codigo}").one_or_none()
        if regla is None:
            regla = RowLevelSecurityFilter(name=f"rls_{codigo}")
            db.session.add(regla)
        regla.filter_type = "Regular"
        regla.clause = f"clinica_codigo = '{codigo}'"
        regla.description = f"Solo filas de la clínica {codigo}"
        regla.tables = [citas, carga]
        regla.roles = [rol]
    dash.roles = roles
    db.session.commit()
    print(f"Superset listo: dashboard /superset/dashboard/{DASHBOARD_SLUG}/, clínicas {CLINICAS}")


def _posiciones(filas) -> dict:
    pos = {
        "DASHBOARD_VERSION_KEY": "v2",
        "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
        "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
        "HEADER_ID": {"id": "HEADER_ID", "type": "HEADER", "meta": {"text": "MediCitas · Indicadores de citas"}},
    }
    for i, fila in enumerate(filas):
        rid = f"ROW-{i}"
        pos["GRID_ID"]["children"].append(rid)
        pos[rid] = {"type": "ROW", "id": rid, "children": [], "parents": ["ROOT_ID", "GRID_ID"],
                    "meta": {"background": "BACKGROUND_TRANSPARENT"}}
        ancho = 12 // len(fila)
        for g in fila:
            cid = f"CHART-{g.id}"
            pos[rid]["children"].append(cid)
            pos[cid] = {"type": "CHART", "id": cid, "children": [], "parents": ["ROOT_ID", "GRID_ID", rid],
                        "meta": {"chartId": g.id, "width": ancho, "height": 50 if i else 25,
                                 "sliceName": g.slice_name}}
    return pos


def _filtro(fid, nombre, ds, columna, excluidos, multi=True):
    return {
        "id": fid, "name": nombre, "filterType": "filter_select", "type": "NATIVE_FILTER",
        "targets": [{"datasetId": ds.id, "column": {"name": columna}}],
        "defaultDataMask": {"extraFormData": {}, "filterState": {}, "ownState": {}},
        "controlValues": {"multiSelect": multi, "enableEmptyFilter": False, "defaultToFirstItem": False,
                          "inverseSelection": False, "searchAllOptions": False},
        "cascadeParentIds": [], "scope": {"rootPath": ["ROOT_ID"], "excluded": excluidos},
        "description": "",
    }


def _metadatos(citas, carga, graficos) -> dict:
    solo_citas = [g.id for g in graficos if g.datasource_id == carga.id]
    return {
        "native_filter_configuration": [
            _filtro("NATIVE_FILTER-clinica", "Clínica", citas, "clinica_codigo", []),
            _filtro("NATIVE_FILTER-periodo", "Mes de atención", citas, "mes_atencion", solo_citas),
            _filtro("NATIVE_FILTER-profesional", "Profesional", citas, "profesional", solo_citas),
            _filtro("NATIVE_FILTER-servicio", "Servicio", citas, "servicio", solo_citas),
        ],
        "color_scheme": "supersetColors",
        "refresh_frequency": 0,
        "cross_filters_enabled": False,
        "timed_refresh_immune_slices": [],
        "expanded_slices": {},
        "default_filters": "{}",
        "chart_configuration": {},
    }


if __name__ == "__main__":
    with app.app_context():
        main()

---
tags: [etapa2, seguridad]
---

# Aislamiento y privacidad en la capa analítica (E2-10)

## Datos

Todos los datos son sintéticos: la semilla de la Etapa 1 (`scripts/generar_semilla.py`) y el conjunto de control (`analitica/datos/control/`). La capa analítica no recibe nada de pacientes:

| Dato | ¿Llega a lotes, warehouse o logs? |
|---|---|
| Identificación, nombre, contacto o fecha de nacimiento del paciente | No. La cuenta del ETL no puede leer la tabla `paciente`. |
| `paciente_id` | No se extrae |
| Notas clínicas | No. Sin permiso sobre `nota_clinica`. |
| Motivo de cancelación (texto libre) | No. Sin permiso sobre esa columna. |
| Bitácora de auditoría, usuarios | No |
| Nombres de profesionales, servicios, clínicas | Sí: son los desgloses que pide el enunciado |

La cuarentena guarda el registro original en JSON: son los mismos campos del lote, sin datos de pacientes.

## Quién entra a qué

| Actor | Superset | SQL Lab | Conexión / datasets / RLS | Thrift Server, metastore, volumen |
|---|---|---|---|---|
| Admin de clínica (`admin.<codigo>`) | Dashboard, solo su clínica | No | No | No |
| Evaluador (`evaluador`) | Todo | Sí | Sí | Sí, desde la máquina anfitriona |
| Servicios (Airflow, Thrift, metastore) | | | | Volumen y metastore, por la red interna |

El volumen `datos_analitica` y el metastore no están expuestos al anfitrión. El Thrift Server, Airflow y Superset escuchan solo en `127.0.0.1`. Los usuarios finales solo tienen cuenta en Superset.

## Superset

`init_superset.py` crea, por cada clínica de `SUPERSET_CLINICAS`:

| Objeto | Detalle |
|---|---|
| Rol `clinica_<codigo>` | Permisos de lectura del dashboard y de los datos de sus gráficos, filtros del dashboard y `datasource_access` sobre `bi.v_citas` y `bi.v_ultima_carga`. Sin `can_write` en gráficos, dashboards ni datasets, sin SQL Lab, sin `can_explore`, sin acceso a la base ni a las reglas RLS. |
| Cuenta `admin.<codigo>` | Solo con ese rol. Clave en `SUPERSET_CLAVE_CLINICAS`. |
| Regla RLS `rls_<codigo>` | Tipo Regular, `clinica_codigo = '<codigo>'`, sobre los dos datasets expuestos, para ese rol |

La RLS la agrega Superset al SQL que manda al warehouse, con `AND`, aunque el usuario cambie los filtros, la cláusula WHERE o los parámetros de la petición. Un filtro del dashboard no autoriza nada: es una comodidad; quien autoriza es la regla.

Los datasets apuntan a vistas de la base `bi`, no a las tablas de `analitica`. Una cuenta de clínica no tiene ningún dataset sobre las tablas base ni permiso para crearlo.

Integración con Keycloak: no se hizo (el enunciado no la exige). La API sigue autenticando con Keycloak como en la Etapa 1.

## Pruebas

`test_ca7_aislamiento.py`, con las cuentas restringidas (no solo con el admin):

| Prueba | Qué intenta | Resultado esperado |
|---|---|---|
| `test_cada_clinica_ve_solo_lo_suyo` | Datos por clínica de los dos datasets | Una sola clínica, con el mismo conteo que ve el admin para ella |
| `test_filtro_manipulado_no_revela_otra_clinica` | Filtro `IN` con otras clínicas; WHERE `... OR 1 = 1` | Vacío o solo la propia |
| `test_la_cache_no_cruza_clinicas` | El admin llena la caché con todas; luego cada clínica pide lo mismo | Cada una recibe solo lo suyo |
| `test_muestras_del_dataset_respetan_rls` | Muestras del dataset | 403 |
| `test_cuenta_de_clinica_sin_permisos_administrativos` | Con sesión de navegador y token CSRF válidos: listar conexiones, leer reglas RLS, editar o crear datasets (sobre `hechos_cita`), SQL Lab, crear gráficos | 403 en todos (no un error de CSRF) |
| `test_dashboard_visible_y_graficos_con_datos_propios` | Abrir el dashboard | 200 |

Solo hay un dashboard, así que "acceder a otro dashboard" se cubre por el lado de los datos: aunque una cuenta armara otra consulta sobre el mismo dataset, la RLS se aplica igual (es lo que prueban las tres primeras).

## Secretos

`.env` no se versiona. `.env.example` trae valores de desarrollo. Las claves de PostgreSQL de Hive, Airflow y Superset, la clave Fernet de Airflow y la `SECRET_KEY` de Superset llegan por entorno.

## Relacionado

- [Multitenancy](../etapa1/multitenancy.md)
- [Identidad (Keycloak)](../etapa1/identidad.md)
- [Indicadores](indicadores.md)
- [Pruebas de la Etapa 2](pruebas.md)
- [Inicio](../Inicio.md)

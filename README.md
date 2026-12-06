# MediCitas

Plataforma SaaS multi-tenant de gestión de citas médicas: una empresa la vende a muchas clínicas a la vez y los datos de cada clínica quedan estrictamente aislados de las demás.

## Arranque

Requisito: Docker con Docker Compose.

```
cp .env.example .env
docker compose up --build
```

Levanta cuatro servicios y deja el sistema listo:

| Servicio | Puerto | Qué hace al arrancar |
|---|---|---|
| `db` (PostgreSQL 16) | 5432 | Corre `db/init/`: roles, esquema, reglas, permisos y RLS, índices y semilla |
| `keycloak` | 8080 | Importa el realm `medicitas` con roles, clients y usuarios de prueba |
| `redis` | interno | Caché de disponibilidad |
| `api` (Go) | 8000 | Espera a los otros tres sanos y sirve `/api/v1` |

La primera vez Keycloak tarda alrededor de un minuto. Listo cuando `curl localhost:8000/api/v1/salud` responde `{"estado":"ok"}`. Los servicios se hablan por nombre (`db`, `redis`, `keycloak`) dentro de la red de Compose.

Para empezar de cero (base y realm nuevos): `docker compose down -v && docker compose up --build`.

## Etapa 2: Capa analítica OLAP

La Etapa 2 suma, sobre el mismo sistema, una capa analítica por lotes: Spark extrae del OLTP con una cuenta de solo lectura, transforma con PySpark, publica tablas Parquet catalogadas en Hive Metastore y Superset las consulta por Spark Thrift Server. Airflow coordina el proceso. La versión entregada de la Etapa 1 es el tag `etapa-1`.

```
cp .env.example .env
docker compose up --build -d     # o: make arrancar
make carga-inicial               # carga histórica (primer lote)
make dag                         # incremental por Airflow
make pruebas                     # Etapa 1 + Etapa 2
make limpiar                     # borra todo, incluidos volúmenes
```

| Consola | URL | Usuario |
|---|---|---|
| Superset | http://localhost:8088/superset/dashboard/medicitas-indicadores/ | `evaluador` (admin) o `admin.<clínica>` |
| Airflow | http://localhost:8081 | `evaluador` |
| Spark SQL (beeline, DBeaver) | `jdbc:hive2://localhost:10000/analitica` | sin clave |

Claves en `.env` (`SUPERSET_ADMIN_PASSWORD`, `SUPERSET_CLAVE_CLINICAS`, `AIRFLOW_ADMIN_PASSWORD`). La primera vez el arranque completo tarda unos minutos (Keycloak, metastore y Superset). Recomendado: 8 GB para Docker.

Otros comandos: `make estado` (checkpoint y lotes pendientes), `make reprocesar DESDE=2026-10 HASTA=2026-11`, `make recuperar`, `make control`, `make prueba-ca1`, `make exportar-superset`.

| Documento | Contenido |
|---|---|
| [docs/etapa2/PLAN.md](docs/etapa2/PLAN.md) | Plan, reparto y orden de trabajo |
| [docs/etapa2/arquitectura.md](docs/etapa2/arquitectura.md) | Diagrama, servicios, versiones, puertos, volúmenes, cuentas, recursos medidos |
| [docs/etapa2/extraccion.md](docs/etapa2/extraccion.md) | Esquema de extracción, corte, checkpoint, lotes, carga inicial e incremental (E2-1 a E2-4) |
| [docs/etapa2/etl-y-dag.md](docs/etapa2/etl-y-dag.md) | Transformación PySpark, cuarentena, DAG (E2-5, E2-6) |
| [docs/etapa2/modelo.md](docs/etapa2/modelo.md) | Estrella, diccionario, particionamiento, validaciones, SCD2 (E2-7) |
| [docs/etapa2/publicacion.md](docs/etapa2/publicacion.md) | Idempotencia, publicación y recuperación de particiones (E2-8) |
| [docs/etapa2/indicadores.md](docs/etapa2/indicadores.md) | Fórmulas, limitaciones, Superset y caché (E2-9) |
| [docs/etapa2/seguridad.md](docs/etapa2/seguridad.md) | Privacidad, roles, RLS (E2-10) |
| [docs/etapa2/pruebas.md](docs/etapa2/pruebas.md) | Matriz requisito, prueba, evidencia |
| [docs/etapa2/optimizacion.md](docs/etapa2/optimizacion.md) | Experimento de optimización (E2-12) |
| [docs/etapa2/video.postman_collection.json](docs/etapa2/video.postman_collection.json) | Colección de Postman con las peticiones del video |
| [video-demo-etapa-2.mp4](video-demo-etapa-2.mp4) | Video de la entrega de la Etapa 2 |

Estructura nueva: `analitica/etl` (jobs PySpark), `analitica/dags`, `analitica/sql/indicadores`, `analitica/docker` (imágenes y arranque de Hive, Airflow y Superset), `analitica/datos/control`, `analitica/pruebas`, `analitica/superset/export`, `analitica/evidencia`, `Makefile`.

## Pruebas

Con el stack arriba, un solo comando corre las unitarias y las de integración contra el stack real:

```
docker compose exec api go test -count=1 ./...
```

No hace falta preparar datos. La prueba de carrera sola, con detalle:

```
docker compose exec api go test -count=1 -run Carrera -v ./pruebas/
```

Qué prueba cubre cada requisito e invariante: [docs/etapa1/pruebas.md](docs/etapa1/pruebas.md).

## Usuarios de prueba

Clave de todos: `Medicitas.2026` (para dev).

| Usuario | Rol |
|---|---|
| `plataforma` | admin de plataforma (sin clínica) |
| `admin.<c>` | admin de clínica |
| `recepcion.<c>`, `recepcion2.<c>` | recepción |
| `prof1.<c>` a `prof4.<c>` | profesional |

con `<c>` en `central-cartago`, `san-pedro`, `bella-vista`.

Pedir un token:

```
curl -s -d grant_type=password -d client_id=medicitas-cli -d username=recepcion.central-cartago \
     -d password=Medicitas.2026 http://localhost:8080/realms/medicitas/protocol/openid-connect/token | jq -r .access_token
```

## Contrato de la API

Prefijo `/api/v1`. Todas las rutas salvo `/salud` exigen `Authorization: Bearer <token de Keycloak>`. Sin token o con token inválido: 401. Con token válido sin el rol requerido: 403. La clínica sale siempre de la identidad; un `clinica_id` en la petición se ignora.

Forma de todo error: `{"error": {"codigo": "ESPACIO_TOMADO", "mensaje": "texto corto"}}`. Un recurso inexistente o de otra clínica responde 404 en ambos casos. Un cuerpo mal formado o un dato inválido responde 422. Ninguna entrada del usuario produce 500.

Roles: P = plataforma, A = admin de clínica, R = recepción, Pr = profesional.

### Plataforma y clínica

| Método y ruta | RF | Roles | Entrada | Salida y códigos |
|---|---|---|---|---|
| GET `/salud` | | público | | 200 `{"estado":"ok"}` |
| GET `/plataforma/clinicas` | RF1 | P | | 200 lista de clínicas (sin datos clínicos) |
| POST `/plataforma/clinicas` | RF1 | P | `{codigo, nombre, zona_horaria, admin:{username, nombre, apellidos, correo, clave}}` | 201 `{clinica, admin}`; 409 `DUPLICADO`; 422; 502 `PROVEEDOR_IDENTIDAD` |
| GET `/usuarios?activo=` | RF2 | A | | 200 lista |
| POST `/usuarios` | RF2 | A | `{username, nombre, apellidos, correo, clave, rol}` (rol: `admin_clinica`, `recepcion` o `profesional`) | 201; 409 `DUPLICADO`; 422 |
| PATCH `/usuarios/{id}` | RF2 | A | `{rol}` | 200; 404; 409 `AUTOGESTION` (sobre uno mismo) o `USUARIO_INACTIVO` |
| DELETE `/usuarios/{id}` | RF2 | A | | 204 baja lógica (inactivo en la base y deshabilitado en Keycloak; idempotente); 404; 409 `AUTOGESTION` |

### Catálogo

| Método y ruta | RF | Roles | Entrada | Salida y códigos |
|---|---|---|---|---|
| GET `/especialidades` | RF3 | A R Pr | | 200 |
| POST `/especialidades` | RF3 | A | `{nombre}` | 201; 409 `DUPLICADO` |
| GET `/servicios?activo=` | RF3 | A R Pr | | 200 |
| POST `/servicios` | RF3 | A | `{nombre, duracion_min, especialidad_id}` (5 a 480, múltiplo de 5) | 201; 404 especialidad; 409; 422 |
| PATCH `/servicios/{id}` | RF3 | A | `{nombre?, activo?}` | 200; 404; 422 `CAMPO_INMUTABLE` si trae `duracion_min` (I4) |
| GET `/profesionales?servicio_id=` | RF4 | A R Pr | | 200 con `servicio_ids` |
| GET `/profesionales/{id}` | RF4 | A R Pr | | 200; 404 |
| POST `/profesionales` | RF4 | A | `{nombre, especialidad_id, usuario_id?}` (usuario activo con rol profesional) | 201; 404; 409; 422 |
| PUT `/profesionales/{id}/servicios` | RF4 | A | `{servicio_ids: [...]}` (reemplaza el conjunto) | 200; 404; 422 `ESPECIALIDAD_NO_COINCIDE` |

### Agenda

| Método y ruta | RF | Roles | Entrada | Salida y códigos |
|---|---|---|---|---|
| GET `/profesionales/{id}/horarios` | RF5 | A, Pr (propio) | | 200; 403; 404 |
| POST `/profesionales/{id}/horarios` | RF5 | A, Pr (propio) | `{dia_semana (1 lunes..7), hora_inicio "08:00", hora_fin "12:00"}` | 201; 409 `HORARIO_SOLAPADO`; 422 |
| DELETE `/horarios/{id}` | RF5 | A, Pr (propio) | | 204; 404; 409 `HORARIO_CON_CITAS` (I3) |
| GET `/profesionales/{id}/bloqueos?desde&hasta` | RF6 | A, Pr (propio) | | 200 |
| POST `/profesionales/{id}/bloqueos` | RF6 | A, Pr (propio) | `{inicio, fin, motivo}` (ISO 8601 con zona) | 201 `{bloqueo, conflictos:[citas vigentes dentro]}`; 422 |
| DELETE `/bloqueos/{id}` | RF6 | A, Pr (propio) | | 204; 404 |
| GET `/profesionales/{id}/conflictos` | RF6 | A R, Pr (propio) | | 200 citas vigentes que caen en bloqueos |
| GET `/disponibilidad?profesional_id&servicio_id&fecha=AAAA-MM-DD` | RF7 | A R Pr | | 200 `{fecha, profesional_id, servicio_id, espacios:[{inicio, fin}], fuente:"cache"\|"base"}` |
| GET `/disponibilidad/servicio?servicio_id&desde&hasta` | RF8 | A R Pr | rango máximo 14 días | 200 `{servicio_id, profesionales:[{profesional_id, nombre, dias:[{fecha, espacios}]}]}` |
| GET `/agenda?fecha&profesional_id?` | RF20 | A R, Pr (la suya) | | 200 citas del día ordenadas por hora, con nombres |
| GET `/reportes/citas-por-estado?desde&hasta` | RF21 | A R | fechas AAAA-MM-DD, `hasta` incluido | 200 `{reservada, atendida, ausente, cancelada, reprogramada}` |

### Citas

| Método y ruta | RF | Roles | Entrada | Salida y códigos |
|---|---|---|---|---|
| POST `/citas` | RF9 | A R | `{paciente_id, profesional_id, servicio_id, inicio}` | **201 concedida**; **409 `ESPACIO_TOMADO`** o `PACIENTE_OCUPADO` (espacio ya tomado); **422** o 404 (solicitud inválida: `FUERA_DE_HORARIO`, `EN_BLOQUEO`, `SERVICIO_NO_HABILITADO`, `INACTIVO`, ...) |
| GET `/citas/{id}` | | A R Pr | | 200; 404 |
| POST `/citas/{id}/reprogramar` | RF10 | A R | `{inicio, profesional_id?}` | 201 cita nueva (`cita_origen_id` = la vieja); 409; 422 |
| POST `/citas/{id}/cancelar` | RF11 | A R | `{motivo}` | 200; 409 `TRANSICION_INVALIDA` |
| POST `/citas/{id}/desenlace` | RF12 | A R Pr | `{desenlace: "atendida"\|"ausente"}` | 200; 409; 422 `DESENLACE_PREMATURO` |
| POST `/citas/{id}/nota` | RF15 | Pr (quien atendió) | `{contenido}` | 201; 403 `NOTA_NO_PERMITIDA`; 409 si ya tiene |
| GET `/citas/{id}/nota` | RF15 | Pr (quien atendió) | | 200; 404 |

### Pacientes y bitácora

| Método y ruta | RF | Roles | Entrada | Salida y códigos |
|---|---|---|---|---|
| GET `/pacientes?buscar&limite&desplazamiento` | RF14 | A R Pr | `buscar`: identificación exacta o parte del nombre | 200 **sin** datos de contacto |
| POST `/pacientes` | RF14 | A R | `{identificacion, nombre, apellidos, fecha_nacimiento, telefono?, correo?}` | 201; 409 `DUPLICADO`; 422 |
| GET `/pacientes/{id}` | RF14 | A R Pr | | 200 con contacto (se audita); 404 |
| PATCH `/pacientes/{id}` | RF14 | A R | campos opcionales; `""` borra teléfono o correo | 200; 404; 422 |
| GET `/pacientes/{id}/historial` | RF16 | A R Pr | | 200 citas con estado, la más reciente primero |
| GET `/auditoria?usuario_id&paciente_id&desde&hasta&limite` | RF19 | A | | 200 |

Bitácora (RF18): se registra la lectura y la escritura de datos de contacto (`GET`, `POST`, `PATCH` de un paciente) y de notas clínicas, en la misma transacción que la operación.

## Documentación

Toda la documentación está enlazada entre sí y se puede abrir como vault de Obsidian desde la raíz del repositorio ("Open folder as vault"). El punto de entrada es [docs/Inicio.md](docs/Inicio.md).

| Documento | Contenido |
|---|---|
| [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md) | **Empezar acá.** Sistema completo (Etapa 1 y 2): componentes, conexiones, flujo de un dato, garantías e índice de documentos |
| [CLAUDE.md](CLAUDE.md) | Mapa del repositorio y reglas para asistentes de IA (también [api/](api/CLAUDE.md), [db/](db/CLAUDE.md) y [analitica/CLAUDE.md](analitica/CLAUDE.md)) |
| [docs/etapa1/diseno.md](docs/etapa1/diseno.md) | Diagrama ER, diccionario de datos, 3FN paso a paso, desnormalizaciones |
| [docs/etapa1/multitenancy.md](docs/etapa1/multitenancy.md) | Comparación de estrategias, la elegida y sus trade-offs, evidencia de I5 |
| [docs/etapa1/concurrencia.md](docs/etapa1/concurrencia.md) | La pregunta rectora, nivel de aislamiento, deadlock |
| [docs/etapa1/identidad.md](docs/etapa1/identidad.md) | Keycloak, validación del token, cómo se asocia la identidad con la clínica |
| [docs/etapa1/cache.md](docs/etapa1/cache.md) | Clave, invalidación por versiones, medición antes y después |
| [docs/etapa1/pruebas.md](docs/etapa1/pruebas.md) | Informe de pruebas y trazabilidad a RF, invariantes y criterios |
| [docs/etapa1/CONTRATO.md](docs/etapa1/CONTRATO.md) | Contrato técnico interno del grupo |
| [docs/declaracion-ia.md](docs/declaracion-ia.md) | Declaración de uso de inteligencia artificial |

## Estructura

```
docker-compose.yml, .env.example
db/init/        00_roles.sh, 01_esquema.sql, 02_reglas.sql, 03_seguridad.sql, 04_indices.sql, 05_semilla.sql (generado)
keycloak/       realm-base.json, medicitas-realm.json (generado)
scripts/        generar_semilla.py
analitica/      etl, dags, sql/indicadores, rendimiento, docker, datos/control, pruebas, superset/export, evidencia
api/            cmd/api, cmd/medircache, internal/{auth,cache,citas,config,db,disponibilidad,errores,http,identidad,keycloak}, pruebas/
docs/           Inicio.md (índice), etapa1/, etapa2/, declaracion-ia.md
```

Los datos semilla se regeneran con `python3 scripts/generar_semilla.py` (determinista).

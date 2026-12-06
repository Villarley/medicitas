---
tags: [etapa2, entrega]
---

# Guion del video (hasta 10 minutos)

El enunciado pide mostrar: una operación del OLTP hasta su indicador en Superset, el dashboard y sus filtros, el DAG, una repetición sin duplicados y la recuperación de una carga interrumpida. No hace falta editar: si un paso tarda, se pausa la grabación y se retoma, en vez de cortar después.

Las operaciones por API se pueden hacer con la colección de Postman [video.postman_collection.json](video.postman_collection.json) (recomendado, se ve más claro en cámara) o con los comandos sin Postman del final. Los pasos que no tienen API (psql, cortar la publicación, recuperar, contar hechos) se hacen siempre en la terminal.

Todo lo de este guion se probó el 5 y el 6 de diciembre sobre la pila local, incluida la colección completa (19 peticiones, 39 comprobaciones).

## Antes de grabar

### 1. Dejar la base limpia (unos 10 minutos)

```bash
make limpiar && make arrancar && make carga-inicial
docker compose ps
```

`make limpiar` borra la base local, que solo tiene datos sembrados. Sin este paso el dashboard muestra citas de prueba con fechas de 2027 a 2029. Esperar a que todos los servicios digan `healthy`; `airflow-webserver` es el último y puede tardar un par de minutos más.

### 2. Postman

1. Importar `docs/etapa2/video.postman_collection.json` (File, Import).
2. Correr la carpeta **0. Preparación** con el Runner (clic derecho en la carpeta, Run). Saca el token, busca un espacio libre y elige un paciente. Las cuatro peticiones tienen que quedar en verde; en la consola de Postman aparece "Espacio libre: <profesional> el <fecha>".
3. El token de Keycloak dura pocos minutos. Si durante la grabación una petición responde **401**, volver a enviar "Token de recepción (Central Cartago)" y seguir.

### 3. Ventanas y pestañas

| Ventana | Qué tiene | Cuenta |
|---|---|---|
| Navegador, pestaña 1 | http://localhost:8088/superset/dashboard/medicitas-indicadores/ | `admin.central-cartago`, clave `Clinica.2026` |
| Navegador, ventana privada | El mismo dashboard | `admin.san-pedro`, clave `Clinica.2026` |
| Navegador, pestaña 2 | http://127.0.0.1:8081 (Airflow, con `127.0.0.1` y no `localhost`), DAG `medicitas_etl` | `evaluador`, clave `Evaluador.2026` |
| Navegador, pestaña 3 | El diagrama de [Arquitectura](arquitectura.md) en GitHub u Obsidian | |
| Postman | La colección, carpetas 1 a 5 cerradas | |
| Terminal 1 | Raíz del repositorio, letra grande | |
| Terminal 2 | `psql` abierto (ver abajo) | |

San Pedro va en ventana privada porque Superset guarda una sola sesión por navegador.

Airflow va en `127.0.0.1` porque el navegador manda a `localhost:8081` también las cookies de Superset (8088) y Keycloak (8080): las cookies no se separan por puerto, y juntas pasan el límite de tamaño de encabezados de Airflow, que responde "Request Header Fields Too Large". Con `127.0.0.1` el navegador las trata como otro sitio.

Terminal 2: abrir `psql` y dejarlo abierto toda la grabación. Para salir: `\q`. Cada consulta del guion se pega entera, con el punto y coma.

```bash
docker compose exec db sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB'
```

Correr una vez la consulta de "Últimas citas que cambiaron" (bloque 2:40) para que quede lista con la flecha arriba.

### 4. Ensayo

Hacer el recorrido completo una vez sin grabar y tomar el tiempo. Lo que más varía es lo que tarda cada corrida del DAG (30 a 60 segundos). Después del ensayo, repetir el paso 1 para empezar limpio, o como mínimo volver a correr la carpeta 0 de Postman.

## Recorrido

| Tiempo | Bloque |
|---|---|
| 0:00 a 0:40 | Presentación |
| 0:40 a 1:20 | La pila |
| 1:20 a 2:40 | Dashboard y filtros |
| 2:40 a 4:20 | De la API al OLTP |
| 4:20 a 5:20 | El DAG y el indicador actualizado |
| 5:20 a 6:20 | Repetición sin duplicados |
| 6:20 a 8:00 | Carga interrumpida y recuperación |
| 8:00 a 8:45 | Aislamiento entre clínicas |
| 8:45 a 9:30 | Optimización medida |
| 9:30 a 10:00 | Pruebas y cierre |

### 0:00 a 0:40. Presentación

**Pantalla:** pestaña 3, el diagrama de arquitectura.

**Hacer:** recorrer el diagrama con el cursor de izquierda a derecha.

**Decir:** MediCitas es la plataforma de citas de la Etapa 1. En la Etapa 2 le agregamos una capa analítica por lotes: la API escribe en PostgreSQL, Spark extrae los cambios por lotes, los valida y arma un modelo en estrella en Parquet, Hive Metastore guarda el catálogo, Spark Thrift Server lo expone por SQL y Superset muestra los indicadores. Airflow coordina todo. Después, una frase por integrante sobre qué hizo cada uno.

### 0:40 a 1:20. La pila

**Pantalla:** terminal 1.

**Hacer:** `docker compose ps`.

**Decir:** todo levanta con un solo `docker compose up --build -d`. Superset se configura por script al arrancar: conexión, datasets, gráficos, dashboard, roles y reglas de seguridad, sin clics. Señalar `airflow-scheduler`, `spark-thrift`, `hive-metastore` y `superset`.

### 1:20 a 2:40. Dashboard y filtros

**Pantalla:** pestaña 1, dashboard como `admin.central-cartago`.

**Hacer:**

1. Recorrer los cuatro indicadores de arriba abajo: a) citas por estado y mes, b) tasa de ausentismo, c) tasa de cancelación, d) anticipación promedio en horas. Leer la fórmula que aparece debajo de cada número grande.
2. Abrir el panel de filtros (izquierda): Clínica, Mes de atención, Profesional, Servicio. Elegir un mes y mostrar que todo el dashboard cambia. Quitar el filtro.
3. Bajar a las tablas de desglose: ausentismo por profesional, cancelación por servicio, anticipación por profesional y servicio.
4. Mostrar la tabla "Última carga completada" (hora y aplicación).
5. **Decir en voz alta** la tasa de cancelación y la cantidad de canceladas de diciembre en la tabla de citas por estado: es el número que va a cambiar.

**Decir:** las fórmulas salen de consultas SQL versionadas en `analitica/sql/indicadores/`, y un conjunto de control calculado a mano comprueba que los números sean correctos.

### 2:40 a 4:20. De la API al OLTP

**Pantalla:** Postman y terminal 2 (psql), alternando.

**Hacer:**

1. Postman, carpeta **1**, enviar **Reservar cita**. Mostrar la respuesta: `201`, `"estado": "reservada"`.
2. Terminal 2, últimas citas que cambiaron: la cita nueva arriba, `reservada`, `version` 1, y su `cambio_seq`. No hace falta copiar el id.

   ```sql
   SELECT LEFT(id::text, 8) AS cita, estado, version, cambio_seq
   FROM cita
   ORDER BY cambio_seq DESC
   LIMIT 3;
   ```

   Si se quiere ver completa (con la hora y el motivo de cancelación):

   ```sql
   SELECT id, estado, version, cambio_seq, inicio, motivo_cancelacion
   FROM cita
   WHERE id = (SELECT id FROM cita ORDER BY cambio_seq DESC LIMIT 1);
   ```

   Para una cita en particular, cambiar el `WHERE` por `WHERE id = 'pegar-el-cita_id-de-postman';`.

3. Postman, enviar **Cancelar cita**. Respuesta `200`, `"estado": "cancelada"`.
4. Terminal 2, la misma consulta otra vez (flecha arriba): la cita ahora `cancelada`, `version` 2 y un `cambio_seq` mayor. La consulta completa muestra además el motivo `Demo video`.
5. Opcional, los triggers de `cita`: `cita_zz_version` es el que sube la versión y asigna el `cambio_seq`.

   ```sql
   SELECT tgname
   FROM pg_trigger
   WHERE tgrelid = 'cita'::regclass AND NOT tgisinternal
   ORDER BY tgname;
   ```

6. Opcional, el último número de secuencia: la extracción lee hasta un corte sobre este número.

   ```sql
   SELECT MAX(cambio_seq) AS ultimo_cambio FROM cita;
   ```

**Decir:** cada cambio a una cita sube su versión y le asigna un número de secuencia nuevo, en la misma transacción, con un trigger. La extracción lee por ese número: toma todo lo que está entre el último punto de control y un corte fijo, así que no se pierde ni se lee dos veces un cambio. La versión es lo que después permite quedarse con el estado más reciente aunque una cita llegue repetida.

Si la reserva responde `409 PACIENTE_OCUPADO`, la colección ya pasó al siguiente paciente: volver a enviar.

### 4:20 a 5:20. El DAG y el indicador actualizado

**Pantalla:** Postman, después Airflow (pestaña 2), después Superset (pestaña 1).

**Hacer:**

1. Postman, carpeta **2**: enviar **Despausar el DAG** y **Lanzar corrida incremental** (equivale a `make dag`).
2. Pasar a Airflow, abrir `medicitas_etl`, la corrida nueva, vista **Graph**. Las siete tareas en orden: `id_aplicacion` → `recuperar_publicacion` → `extraer` → `transformar` → `validar` → `publicar` → `verificar`. Ir viendo cómo se ponen verdes.
3. Mientras corre: mostrar **Details** del DAG (2 reintentos por tarea, una sola corrida activa a la vez) y el botón **Trigger DAG w/ config** con los parámetros `modo`, `desde_mes` y `hasta_mes`.
4. Cuando termine, abrir el log de `transformar` y de `publicar`: leídos, válidos, rechazados y aplicados.
5. En Postman, **Tareas de la corrida** muestra lo mismo en una lista (todas `success`).
6. Volver a Superset y refrescar el dashboard: la tasa de cancelación y las canceladas de diciembre cambiaron, y "Última carga completada" tiene la hora nueva.

**Decir:** `recuperar_publicacion` va primero a propósito: si una corrida anterior se cayó publicando, esta la completa o la revierte antes de hacer nada nuevo. `verificar` revisa después de publicar que no haya duplicados ni citas perdidas.

### 5:20 a 6:20. Repetición sin duplicados

**Pantalla:** terminal 1 y Postman.

**Hacer:**

1. Terminal 1, contar hechos. Sale `(total, citas distintas)`: los dos números son iguales.

   ```bash
   docker compose exec airflow-scheduler python -c "
   import sys; sys.path.insert(0, '/opt/medicitas')
   from etl.verificacion import consultar
   print(consultar('SELECT COUNT(*), COUNT(DISTINCT cita_id) FROM bi.v_citas'))"
   ```

2. Postman, carpeta **3**, **Lanzar reproceso** (equivale a `make reprocesar DESDE=2026-11 HASTA=2026-12`). Enviar **Estado del reproceso** hasta que diga `success`.
3. Contar otra vez (flecha arriba): la misma cantidad, una fila por cita.
4. Refrescar Superset: los indicadores no cambiaron.

**Decir:** reprocesar vuelve a armar esos meses con los lotes ya guardados y los publica de nuevo. Como hay una fila por cita y gana la versión mayor, procesar lo mismo dos veces da el mismo resultado. Lo cubre la prueba `test_repetir_lote`.

### 6:20 a 8:00. Carga interrumpida y recuperación

**Pantalla:** Postman, después terminal 1, después Superset.

**Hacer:**

1. Postman, carpeta **4**: **Buscar otro espacio libre** y **Reservar cita para la prueba**. Hace falta un cambio nuevo; sin él, el ciclo dice "No hay lotes pendientes" y no llega a publicar.
2. Terminal 1, cortar la publicación a la mitad. Se ve `FALLA` en la salida. El `grep` deja solo las líneas del ETL; sin él sale una traza larga del cliente del metastore, que reintenta y sigue.

   ```bash
   docker compose exec -e MEDICITAS_FALLA=publicacion_parcial airflow-scheduler python -m etl.cli ciclo 2>&1 |
     grep -E "Lote|Staging|FALLA|Publicada"
   ```

3. El lote queda pendiente y el punto de control no avanzó:

   ```bash
   make estado
   ```

4. La capa está en `publicando` y la vista se niega a responder:

   ```bash
   docker compose exec airflow-scheduler python -c "
   import sys; sys.path.insert(0, '/opt/medicitas')
   from etl.verificacion import consultar
   print(consultar('SELECT estado, aplicacion_id FROM analitica.ctl_estado_capa'))
   try: print(consultar('SELECT COUNT(*) FROM bi.v_citas'))
   except Exception: print('Vista bloqueada mientras la capa está publicando')"
   ```

5. Refrescar Superset: los gráficos dan error en vez de mostrar números a medias. Este es el punto importante.
6. Recuperar: termina la publicación (`Publicada`).

   ```bash
   make recuperar 2>&1 | grep -E "Recuperación|Publicada"
   ```
7. Refrescar Superset: vuelve a responder, con la cita nueva incluida. Contar hechos (el comando del bloque 5:20): una fila por cita.

**Decir:** publicar es cambiar a qué carpeta apunta cada partición en el catálogo. Antes de empezar se escribe un diario con lo que se va a cambiar y se pone una bandera en `publicando`. Mientras la bandera está puesta, las vistas fallan a propósito con `assert_true`, así nadie ve una mezcla de datos viejos y nuevos. Si el proceso muere a la mitad, `recuperar` lee el diario y termina o revierte. Un lote a medio escribir en la extracción queda como `.tmp` y nunca se da por listo.

### 8:00 a 8:45. Aislamiento entre clínicas

**Pantalla:** ventana privada (`admin.san-pedro`) y Postman.

**Hacer:**

1. Refrescar el dashboard: los números son solo de San Pedro y son distintos a los de Central Cartago.
2. Mostrar que en el menú no hay SQL Lab y que no se puede editar un dataset ni un gráfico.
3. Postman, carpeta **5**: **Token de recepción (San Pedro)** y **Otra clínica pide la cita**. Responde `404 Cita no encontrada` para la cita de Central Cartago.
4. Opcional, terminal 2: las únicas columnas que puede leer la cuenta del ETL (solo analíticas, nada de pacientes).

   ```sql
   SELECT table_name, STRING_AGG(column_name, ', ' ORDER BY column_name) AS columnas
   FROM information_schema.column_privileges
   WHERE grantee = 'medicitas_etl' AND privilege_type = 'SELECT'
   GROUP BY table_name
   ORDER BY table_name;
   ```

5. Opcional: la cuenta del ETL no tiene acceso a pacientes, notas, auditoría ni usuarios (tiene que salir 0).

   ```sql
   SELECT COUNT(*) AS tablas_sensibles_visibles
   FROM information_schema.table_privileges
   WHERE grantee = 'medicitas_etl'
     AND table_name IN ('paciente', 'nota_clinica', 'auditoria', 'usuario');
   ```

**Decir:** en Superset cada clínica tiene su rol y una regla de seguridad por fila, que se aplica aunque alguien manipule los filtros. En la base, la API ya filtraba por clínica con RLS desde la Etapa 1, y responde 404 en vez de 403 para no revelar que la cita existe. La cuenta del ETL solo puede leer columnas analíticas: nada de nombres, notas ni datos de pacientes llega al warehouse. Detalle en [Seguridad](seguridad.md).

### 8:45 a 9:30. Optimización medida

**Pantalla:** [Optimización medida](optimizacion.md) abierta en Obsidian o GitHub.

**Hacer:** mostrar la tabla de resultados y los dos planes de ejecución.

**Decir:** con 2 millones de citas en 36 meses, la consulta del indicador sin el filtro por mes de atención lee los 36 archivos; con el filtro, Spark poda las particiones y lee uno solo (`PartitionFilters` aparece en el plan de B y no en el de A). Mediana de 0,160 contra 0,122 segundos en diez corridas, y las dos devuelven exactamente lo mismo. El filtro quedó en las cuatro consultas de los indicadores.

### 9:30 a 10:00. Pruebas y cierre

**Pantalla:** [Pruebas de la Etapa 2](pruebas.md), la matriz.

**Decir:** 22 pruebas de la Etapa 2 más CA1, y las 64 de la Etapa 1 siguen pasando. Y la respuesta a la pregunta de la defensa: si un registro se procesa dos veces o una corrida falla y se repite, los indicadores siguen siendo correctos, porque cada cita tiene versión y gana la mayor, el punto de control solo avanza después de validar, y el diario con la bandera completa o revierte una publicación a medias sin que nadie vea datos parciales.

## Comandos sin Postman

Solo si no se usa la colección de Postman.

Variables:

```bash
TOK=$(curl -s -d grant_type=password -d client_id=medicitas-cli -d username=recepcion.central-cartago \
  -d password=Medicitas.2026 http://localhost:8080/realms/medicitas/protocol/openid-connect/token | jq -r .access_token)
A="Authorization: Bearer $TOK"; U=http://localhost:8000/api/v1
```

Buscar un espacio libre:

```bash
curl -s -H "$A" $U/profesionales | jq -r '.[] | .id as $p | (.servicio_ids // [])[] | "\($p) \(.)"' |
while read P S; do for d in $(seq 1 14); do F=$(date -v+${d}d +%F)
  E=$(curl -s -H "$A" "$U/disponibilidad?profesional_id=$P&servicio_id=$S&fecha=$F" | jq -r '.espacios[0].inicio // empty')
  [ -n "$E" ] && { echo "P=$P S=$S INI=$E"; break 2; }; done; done
PAC=$(curl -s -H "$A" "$U/pacientes?limite=1" | jq -r '.[0].id')
```

Copiar `P`, `S` e `INI` que imprime.

Reservar y cancelar:

```bash
R=$(curl -s -H "$A" -H 'Content-Type: application/json' \
  -d "{\"paciente_id\":\"$PAC\",\"profesional_id\":\"$P\",\"servicio_id\":\"$S\",\"inicio\":\"$INI\"}" $U/citas)
ID=$(jq -r .id <<<"$R"); echo $ID
curl -s -H "$A" -H 'Content-Type: application/json' -d '{"motivo":"Demo video"}' $U/citas/$ID/cancelar | jq .estado
make dag
```

## Si algo sale mal

| Síntoma | Qué hacer |
|---|---|
| Postman responde 401 | El token venció. Volver a enviar "Token de recepción (Central Cartago)". |
| "Buscar espacio libre" no encuentra espacio | Volver a enviar: pasa al siguiente servicio. Si se acaban, la agenda está llena; repetir `make limpiar && make arrancar && make carga-inicial`. |
| Reservar responde 409 `PACIENTE_OCUPADO` | Volver a enviar: la colección ya cambió de paciente. |
| Reservar responde otro 409 | Alguien tomó ese espacio. Volver a enviar "Buscar espacio libre" y después reservar. |
| La corrida del DAG queda en `queued` | Hay otra corrida activa (por ejemplo la programada de cada hora). Esperar a que termine. |
| Cortar la publicación dice "No hay lotes pendientes" | Falta un cambio nuevo en el OLTP. Hacer la reserva de la carpeta 4 y repetir. |
| Airflow muestra "Request Header Fields Too Large" | Abrir http://127.0.0.1:8081 en vez de `localhost:8081`, o borrar las cookies de `localhost`. |
| Superset sigue con error después de recuperar | Refrescar con Ctrl+Shift+R; si sigue, `make estado` y `make recuperar` otra vez. |

## Cuidado

- Despausar el DAG deja activa la programación cada hora: puede aparecer una corrida programada en Airflow durante la grabación. No rompe nada (hay una sola corrida activa a la vez), pero conviene saberlo.
- Las pruebas de la Etapa 1 (`make pruebas-etapa1`) crean citas de prueba con fechas lejanas. No correrlas entre el paso 1 y la grabación.
- Cada pasada de la colección deja una cita cancelada y otra reservada. No afecta el video, pero es otra razón para empezar desde una base limpia.

## Relacionado

- [Arquitectura](arquitectura.md)
- [Extracción por lotes](extraccion.md)
- [Transformación y DAG](etl-y-dag.md)
- [Publicación recuperable](publicacion.md)
- [Indicadores](indicadores.md)
- [Seguridad de la capa analítica](seguridad.md)
- [Optimización medida](optimizacion.md)
- [Pruebas de la Etapa 2](pruebas.md)
- [Inicio](../Inicio.md)

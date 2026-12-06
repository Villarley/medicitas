---
tags: [etapa2, etl]
---

# Extracción por lotes (E2-1 a E2-4)

## Qué se agregó al OLTP

`db/init/07_etapa2.sql`:

| Cambio | Para qué |
|---|---|
| `cita.version` | 1 al crear, +1 en cada cambio confirmado. Es la versión monotónica por cita que usa el ETL para no retroceder. |
| `cita.cambio_seq` y la secuencia `cita_cambio_seq` | Número único y creciente en toda la tabla. La extracción pide el rango `(checkpoint, corte]`. |
| `cita.actualizado_en` | Hora del último cambio. Solo informativa. |
| Trigger `cita_zz_version` | Llena las tres columnas en la misma transacción de negocio. Crear, cancelar, reprogramar y registrar desenlace las mueven sin que la API haga nada distinto. |
| `profesional.actualizado_en` y su trigger | Fecha del último cambio de nombre o especialidad. La usa la dimensión SCD2. |
| `etl_tomar_corte()` | Da el corte consistente (ver abajo). |
| Rol `medicitas_etl` | Solo SELECT de columnas analíticas y EXECUTE de la función de corte. |

No hay borrado físico de citas (el trigger `cita_borrar` de la Etapa 1 lo impide). Cancelar y reprogramar son estados.

## Esquema de extracción

`analitica/etl/esquemas.py`, `CRUDO_*`. Todo campo es nullable en el lote crudo: decide la validación.

| Tabla | Columnas | Selección |
|---|---|---|
| cita | cita_id, clinica_id, profesional_id, servicio_id, inicio, fin, estado, cita_origen_id, creada_en, cerrada_en, version, cambio_seq, actualizado_en | `cambio_seq > desde AND cambio_seq <= corte` |
| clinica | clinica_id, codigo, nombre, zona_horaria, activa | foto completa |
| profesional | profesional_id, clinica_id, nombre, especialidad_id, activo, actualizado_en | foto completa |
| servicio | servicio_id, clinica_id, nombre, duracion_min, especialidad_id, activo | foto completa |
| especialidad | especialidad_id, clinica_id, nombre | foto completa |

Lo que no sale del OLTP: pacientes (ni su id), notas clínicas, contactos, usuarios, bitácora y el texto libre del motivo de cancelación. La cuenta `medicitas_etl` ni siquiera tiene permiso para leerlo (`permission denied for table paciente`).

Las dimensiones son chicas y se extraen completas en cada lote. Así un lote siempre trae las dimensiones que referencian sus citas.

## Corte y punto de control

```
checkpoint = /data/control/checkpoint_extraccion.json  (ultimo_seq, 0 la primera vez)
corte      = SELECT corte FROM etl_tomar_corte()
lote       = citas con cambio_seq en (checkpoint, corte]
```

`etl_tomar_corte()` hace `LOCK TABLE cita IN SHARE MODE` y lee el último valor de la secuencia. Ese candado:

1. espera a que confirmen o aborten las transacciones que ya escribieron en `cita` (todas tomaron `ROW EXCLUSIVE` antes de pedir su número, porque el número lo pide el trigger);
2. frena las escrituras nuevas solo mientras se lee la secuencia (milisegundos);
3. se suelta al terminar la sentencia.

Después del corte, cualquier escritura recibe un número mayor y cae en el lote siguiente. Por eso no hay huecos por confirmaciones tardías: no puede aparecer después una fila confirmada con número menor o igual al corte. Tampoco hay empates, porque la secuencia no repite números. Los números de transacciones abortadas quedan como huecos en la secuencia, lo cual no pierde nada.

Por qué no otras opciones:

| Alternativa | Problema |
|---|---|
| Máximo `id` de cita | El id no cambia cuando se cancela o se registra el desenlace: se perderían los cambios en citas existentes. |
| `actualizado_en > última marca` | Dos transacciones pueden tener la misma marca y una transacción larga puede confirmar con una marca anterior a la última leída. Habría que releer una ventana de seguridad y aun así no es exacto. |
| Logical replication / CDC | Funciona en caliente, pero el enunciado no lo pide y agrega infraestructura. |
| Bloquear las escrituras durante toda la lectura | Correcto, pero frena reservas durante segundos. Con la secuencia no hace falta: una fila que cambia después del corte sale del rango y entra en el lote siguiente con su versión nueva. |

La extracción lee con Spark JDBC en una sola consulta por tabla (una foto consistente de esa tabla).

El checkpoint solo avanza después de que el lote está completo, releído y validado. La aplicación al warehouse lleva otro registro (`/data/control/aplicacion.json`): un lote puede estar extraído y pendiente de aplicar, y la próxima corrida lo retoma.

## Lote recuperable

```
/data/raw/lotes/<lote>.tmp/   se escribe acá
   cita/ clinica/ profesional/ servicio/ especialidad/   (Parquet)
   _manifiesto.json            lote_id, ventana, corte, esquema, conteos, estado=completo
/data/raw/lotes/<lote>/        renombrado atómico: recién ahora el lote existe
```

`<lote>` = `L<fecha del corte>_<desde>_<hasta>`. Antes de escribir el manifiesto se relee cada tabla escrita y se cuentan sus filas, y se confirma que ninguna cita cae fuera de la ventana.

| Si el proceso muere... | Queda | La próxima corrida |
|---|---|---|
| escribiendo Parquet | `<lote>.tmp` sin manifiesto | lo ignora y extrae la misma ventana (desde el checkpoint, que no se movió) |
| entre el renombrado y el checkpoint | lote completo y checkpoint viejo | relee esa ventana: dos lotes con citas en común; gana la versión, no se duplica nada |
| después del checkpoint | todo en orden | sigue normal |

Los lotes completos se conservan para auditoría y para reprocesar periodos.

Pruebas: `test_ca4_recuperacion.py` (`test_extraccion_interrumpida_no_deja_lote_listo`, `test_falla_antes_del_checkpoint_se_relee_sin_duplicar`, `test_corte_espera_transacciones_en_curso_y_no_deja_huecos`).

## Carga inicial e incremental (E2-4)

La carga inicial es el primer lote, con checkpoint 0. Usa el mismo corte: no hace falta detener la API. Todo lo confirmado hasta el corte entra en la inicial; todo lo posterior, en el primer incremental.

Una cita puede aparecer en las dos (se creó antes del corte y se canceló después). En la inicial viene con versión 1 y en el incremental con versión 2; el warehouse se queda con la 2. Si por un reintento llega la misma versión dos veces, la segunda se descarta como `VERSION_YA_APLICADA`.

```
make carga-inicial            # python -m etl.cli ciclo --modo inicial
make dag                      # incremental por Airflow
```

`--modo inicial` se niega a correr si ya hay checkpoint, para no rehacer la carga por error.

El incremental nunca borra y recarga el warehouse: solo reconstruye las particiones donde cayó algún cambio (ver [publicacion.md](publicacion.md)).

## Relacionado

- [Diseño del modelo de datos](../etapa1/diseno.md)
- [Concurrencia](../etapa1/concurrencia.md)
- [Transformación y DAG](etl-y-dag.md)
- [Publicación recuperable](publicacion.md)
- [Pruebas de la Etapa 2](pruebas.md)
- [Inicio](../Inicio.md)

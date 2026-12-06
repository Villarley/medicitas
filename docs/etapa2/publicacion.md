---
tags: [etapa2, warehouse]
---

# Actualización idempotente y publicación recuperable (E2-8)

## La pregunta de la defensa

> Si un registro se procesa dos veces o una ejecución falla y se repite, ¿los indicadores siguen siendo correctos?

Sí, por tres mecanismos que no dependen uno del otro:

| Situación | Qué lo resuelve | Dónde |
|---|---|---|
| El mismo registro dos veces en un lote | Ventana por `cita_id`, gana una fila; la otra va a cuarentena como `DUPLICADO` | `transformacion.py`, paso 5 |
| El mismo lote aplicado dos veces | La versión ya está en el hecho: `VERSION_YA_APLICADA`, no se reescribe nada | `transformacion.py`, paso 6 |
| Una versión vieja que llega tarde | `VERSION_ANTIGUA`: nunca reemplaza una versión mayor | `transformacion.py`, paso 6, y la regla `sin_retroceso_de_version` |
| La extracción muere a mitad | El lote queda `.tmp`, el checkpoint no se mueve | [extraccion.md](extraccion.md) |
| La transformación muere a mitad | Staging no es visible; la próxima corrida lo rehace | |
| La publicación muere a mitad | Diario + bandera: las consultas quedan bloqueadas hasta completar o revertir | abajo |

Y una regla de forma: la fila del hecho es la cita, no la versión. No existe un camino por el que la misma `cita_id` quede dos veces (`cita_unica_en_staging`, `cita_unica_en_warehouse`, y la verificación final desde el Thrift Server).

Demostración: `make control` corre `test_repetir_lote` (vuelve a aplicar CTRL_01 con su duplicado y CTRL_02 con su versión atrasada: hechos, dimensiones e indicadores idénticos) y `test_ca4_recuperacion.py` corta el proceso en cada punto.

## Reconstruir solo particiones afectadas

Parquet no tiene `UPDATE` ni `MERGE` transaccional, y no usamos formatos de tabla que lo agreguen. Para cada partición afectada:

```
nueva_particion = (filas publicadas de esa partición  -  citas que vienen en la aplicación)
                  ∪ filas de la aplicación cuyo mes es esa partición
```

Afectadas = meses donde caen las filas nuevas ∪ meses donde esas citas estaban antes. Si una cita cambiara de mes (en el OLTP no pasa porque `inicio` es inmutable, pero el código no lo asume) se reconstruyen la partición vieja, de donde sale, y la nueva, donde entra. Las demás particiones no se leen ni se tocan.

## Copy-on-write por ubicación

Nunca se sobrescribe un directorio visible. Cada versión de una partición vive en su propio directorio:

```
hechos_cita/mes_atencion=2026-11/v_A20261203T051430/part-...parquet   versión anterior
hechos_cita/mes_atencion=2026-11/v_Amanual2026.../part-...parquet      versión nueva
```

y se publica cambiando la ubicación de la partición en el metastore (`ALTER TABLE ... PARTITION (...) SET LOCATION`). Ese cambio es atómico para una partición. Las dimensiones hacen lo mismo con `ALTER TABLE ... SET LOCATION`. Las versiones viejas quedan en disco para auditoría y para revertir.

Esto además evita un problema concreto del Thrift Server: Spark guarda en caché el listado de archivos de cada ruta. Si reemplazáramos archivos dentro de la misma carpeta, una sesión abierta podría seguir viendo el listado viejo (o archivos que ya no existen). Con una carpeta nueva por versión, la ruta es otra y no hay listado viejo que reutilizar.

## Protocolo

```
1. mover staging -> warehouse/v_<aplicacion>   (directorios nuevos, nadie los referencia todavía)
2. escribir diario publicaciones/<aplicacion>.json   estado=preparado, cada cambio: anterior, nueva, pendiente
3. bandera ctl_estado_capa = 'publicando'           desde acá las vistas de Superset fallan
   vaciar la caché de Superset
4. por cada cambio: SET LOCATION / ADD PARTITION, marcarlo 'publicado' en el diario
5. diario estado=aplicado; marcar lotes como aplicados; registrar ctl_ejecucion
6. bandera = 'disponible' con la hora de la última carga; diario estado=completado
7. vaciar la caché de Superset; borrar staging
```

La bandera es una tabla de una fila que se cambia igual que todo lo demás: archivo nuevo en carpeta nueva y `SET LOCATION`.

### Bloqueo de consultas

Las vistas que usa Superset (`bi.v_citas`, `bi.v_ultima_carga`) hacen un `CROSS JOIN` con `ctl_estado_capa` y un filtro `assert_true(estado = 'disponible', 'Capa analitica en publicacion o recuperacion')`. Mientras la bandera no está disponible, cualquier consulta falla con ese mensaje. No se devuelve un resultado parcial ni uno vacío que parezca real. El OLTP y la API siguen funcionando normalmente: el bloqueo es solo de la capa analítica.

### Recuperación

`recuperar()` corre al principio del DAG, al principio de cada `publicar` y con `make recuperar`. Para cada diario que no está `completado` ni `revertido`:

| Situación | Acción |
|---|---|
| Todos los directorios nuevos existen | **Completar**: aplicar todos los cambios otra vez (rehacer un `SET LOCATION` ya hecho no cambia nada), marcar lotes, bandera disponible |
| Falta alguno | **Revertir**: devolver cada cambio ya publicado a su ubicación anterior (o quitar la partición si antes no existía), bandera disponible con la última carga anterior. Los lotes siguen pendientes y la próxima corrida los aplica con otro id. |

En los dos casos la bandera vuelve a `disponible` solo al final.

Pruebas (`test_ca4_recuperacion.py`):

| Prueba | Qué pasa |
|---|---|
| `test_publicacion_interrumpida_bloquea_y_se_completa` | Se corta el proceso después de publicar la primera partición. La bandera queda en `publicando` y la vista falla. `recuperar` completa. Todas las citas que había siguen, las cambiadas tienen su estado nuevo. |
| `test_publicacion_interrumpida_sin_archivos_se_revierte` | Igual, pero además se borra un directorio nuevo pendiente. `recuperar` revierte: el warehouse queda idéntico al de antes y los lotes siguen pendientes. El ciclo siguiente los aplica. |

## Limpieza

Las versiones viejas de particiones y dimensiones se conservan. Con los volúmenes del proyecto ocupan poco. Si hiciera falta, se pueden borrar los `v_*` que no son la ubicación actual de ninguna partición ni aparecen en un diario abierto; no lo automatizamos.

## Relacionado

- [Extracción por lotes](extraccion.md)
- [Modelo dimensional](modelo.md)
- [Indicadores](indicadores.md)
- [Pruebas de la Etapa 2](pruebas.md)
- [Inicio](../Inicio.md)

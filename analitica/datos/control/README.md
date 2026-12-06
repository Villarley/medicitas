---
tags: [etapa2, pruebas]
---

# Conjunto de control

Tres lotes escritos a mano con el mismo formato que produce la extracción. Se cargan con `python -m etl.cli cargar-control --entorno control` y los usa `pruebas/test_control.py`. `esperado.json` se calculó a mano a partir de estas tablas, no corriendo el pipeline.

Identificadores: citas `d1000000-0000-4000-8000-0000000000NN` (NN = número de abajo). Clínicas: control-uno y control-dos en America/Costa_Rica (UTC-6), control-tres en America/Bogota (UTC-5).

## Lote CTRL_01 (carga inicial)

| Cita | Clínica | Profesional | Inicio (UTC) | Hora local | Creada (UTC) | Estado | v | Anticipación |
|---|---|---|---|---|---|---|---|---|
| 1 | uno | Ana | 2026-10-05 15:00 | 10-05 09:00 | 10-01 15:00 | atendida | 2 | 96 h |
| 2 | uno | Ana | 2026-10-06 15:00 | 10-06 09:00 | 10-04 15:00 | ausente | 2 | 48 h |
| 3 | uno | Bruno | 2026-10-07 16:00 | 10-07 10:00 | 10-06 16:00 | cancelada | 2 | 24 h |
| 4 | uno | Bruno | 2026-10-20 16:00 | 10-20 10:00 | 10-10 16:00 | reservada | 1 | 240 h |
| 5 | uno | Ana | 2026-10-21 15:00 | 10-21 09:00 | 10-11 15:00 | reprogramada | 2 | 240 h |
| 6 | uno | Ana | 2026-10-23 15:00 | 10-23 09:00 | 10-12 15:00 | reservada (origen 5) | 1 | 264 h |
| 7 | uno | Bruno | 2026-11-01 03:00 | **10-31 21:00** | 10-29 03:00 | atendida | 2 | 72 h |
| 1 otra vez | | | | | | duplicado exacto | 2 | |
| 9 | dos | Carla | 2026-10-08 14:00 | 10-08 08:00 | 10-07 14:00 | atendida | 2 | 24 h |
| 10 | dos | Carla | 2026-10-09 14:00 | 10-09 08:00 | 10-08 14:00 | atendida | 2 | 24 h |
| 11 | dos | Carla | 2026-10-10 14:00 | 10-10 08:00 | 10-02 14:00 | ausente | 2 | 192 h |
| 12 | tres | Diego | 2026-10-01 04:30 | **09-30 23:30** | 09-28 04:30 | atendida | 2 | 72 h |
| 13 | tres | Diego | 2026-10-02 15:00 | 10-02 10:00 | 10-01 15:00 | cancelada | 2 | 24 h |
| 101 | uno | | | | | estado "perdida" | | rechazo ESTADO_INVALIDO |
| 102 | uno | | | | | cita_id nulo | | rechazo CITA_ID_INVALIDO |
| 103 | uno | | | | | fin antes que inicio | | rechazo RANGO_INVALIDO |
| 104 | uno | inexistente | | | | | | rechazo REF_PROFESIONAL_FALTANTE |

## Lote CTRL_02

La Dra. Ana Uno pasa de Medicina general a Pediatría (`actualizado_en` 2026-10-15).

| Cita | Cambio | Resultado |
|---|---|---|
| 4 | atendida v2 | se aplica |
| 6 | atendida v2 | se aplica |
| 14 | nueva: Ana, 11-03 15:00 UTC, creada 10-20, reservada v1 | se aplica; Pediatría (creada después del cambio) |
| 15 | nueva: Ana, 11-04 15:00 UTC, creada 10-25, cancelada v2 | se aplica; Pediatría |
| 9 | reservada v1 (atrasada) | descarte VERSION_ANTIGUA; sigue atendida |
| 2 | ausente v2 otra vez | descarte VERSION_YA_APLICADA |
| 105 | versión 0 | rechazo VERSION_INVALIDA |
| 106 | inicio "no-es-fecha" | rechazo FECHA_INVALIDA |

## Lote CTRL_03

| Cita | Cambio |
|---|---|
| 14 | ausente v2 (anticipación 11-03 15:00 - 10-20 15:00 = 336 h) |
| 16 | nueva: control-dos, 12-01 14:00 UTC, creada 11-20 14:00, reservada v1 (264 h) |

## Cálculo de los indicadores

Control-uno, octubre (citas 1 a 7): atendidas 1, 4, 6, 7 = 4; ausente 2 = 1; cancelada 3 = 1; reprogramada 5 = 1.
Ausentismo 1 / (4 + 1) = 0,2. Cancelación 1 / (0 + 4 + 1 + 1) = 1/6. Anticipación sin la 5: (96 + 48 + 24 + 240 + 264 + 72) / 6 = 744 / 6 = 124.

Control-uno, noviembre (14 ausente, 15 cancelada): ausentismo 1 / 1 = 1; cancelación 1 / 2 = 0,5; anticipación (336 + 240) / 2 = 288.

Control-uno, diciembre: sin citas, todo sin datos.

Control-dos, octubre (9, 10 atendidas; 11 ausente): ausentismo 1/3; cancelación 0/3 = 0; anticipación (24 + 24 + 192) / 3 = 80.

Control-dos, diciembre (16 reservada): ausentismo sin datos (0 con desenlace); cancelación 0/1 = 0; anticipación 264.

Control-tres, septiembre (12, por la hora local de Bogotá): ausentismo 0/1 = 0; cancelación 0; anticipación 72. Octubre (13 cancelada): ausentismo sin datos; cancelación 1; anticipación 24.

Desglose control-uno octubre: Ana (1 atendida, 2 ausente, 5 reprogramada, 6 atendida) ausentismo 1/3; Bruno (3 cancelada, 4 y 7 atendidas) ausentismo 0.

## Relacionado

- [Pruebas de la Etapa 2](../../../docs/etapa2/pruebas.md)
- [Indicadores](../../../docs/etapa2/indicadores.md)
- [Modelo dimensional](../../../docs/etapa2/modelo.md)
- [Inicio](../../../docs/Inicio.md)

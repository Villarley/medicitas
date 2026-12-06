---
tags: [entrega]
---

# Declaración de uso de inteligencia artificial

## Herramientas usadas

- Claude (Anthropic), usando Claude Code como harness, con acceso al repositorio y al stack de Docker Compose local. Mayoritariamente se utilizó Opus 5.5, Sonnet 5.5 y probamos Zed (IDE) usando Grok 4.7 con el Harness de Cursor.

## Reparto del trabajo en el grupo

- Santiago: infraestructura (Docker Compose, Postgres, Redis, Keycloak), esquema y reglas en el motor, seguridad por perfil y RLS, índices, autenticación, caché y las rutas de RF7 a RF13 con sus pruebas, más [concurrencia.md](etapa1/concurrencia.md), [identidad.md](etapa1/identidad.md) y [cache.md](etapa1/cache.md).
- Fabián: rutas de RF1 a RF6, RF14 a RF16 y RF18 a RF21, sus pruebas, [diseno.md](etapa1/diseno.md), [multitenancy.md](etapa1/multitenancy.md), [pruebas.md](etapa1/pruebas.md), el README completo y la colección de peticiones.

## Qué hizo la herramienta

En distintas sesiones de Claude Code, a partir del enunciado, la herramienta:

1. Comparó el enunciado contra el repositorio y listó lo que faltaba.
2. Ayudó a escribir las rutas de RF1 a RF6, RF14 a RF16 y RF18 a RF21 (`api/internal/http/{ayudas,catalogo,agenda,pacientes,plataforma}.go` y el registro en `rutas_gestion.go`), siguiendo el patrón que ya tenía el código de citas y disponibilidad.
3. Ayudó a escribir las pruebas de integración de esas rutas (`api/pruebas/{plataforma,catalogo,agenda,pacientes,aislamiento_gestion,helpers_gestion}_test.go`) y las unitarias (`api/internal/http/ayudas_test.go`).
4. Capturó los planes de ejecución, encontró que la consulta de citas de RF7 no usaba bien su índice y la reescribió (`api/internal/disponibilidad/servicio.go`).
5. Facilitó redactar [diseno.md](etapa1/diseno.md), [multitenancy.md](etapa1/multitenancy.md), [pruebas.md](etapa1/pruebas.md), el README y la colección `peticiones/medicitas.http`.

Decisiones de diseño que propuso la herramienta:

- No dejar borrar un bloque de horario con citas vigentes dentro (409 `HORARIO_CON_CITAS`). El DELETE va antes del conteo para aprovechar el candado del trigger.
- Exigir que un profesional solo atienda servicios de su especialidad (validación en la API, no en el motor)..
- Reescribir el solape de RF7 como rango sobre `inicio` con la cota de 480 minutos.

## Qué verificó la herramienta

- Una prueba de mutación: quitó el registro de bitácora de `GET /pacientes/{id}` y comprobó que `TestBitacoraDeContacto` falla.
- La protección por triggers de la bitácora, a mano como superusuario.

## Etapa 2

Herramienta: Claude (Anthropic) en una sesión con acceso al repositorio y a un Docker Compose local.

Qué hizo la herramienta, a partir del enunciado de la Etapa 2:

1. Armó el plan de implementación ([PLAN.md](etapa2/PLAN.md)) y el reparto.
2. Propuso y escribió la versión de cita y la función de corte en el OLTP (`db/init/06_etl_rol.sh`, `07_etapa2.sql`).
3. Escribió el Compose de la capa analítica, las imágenes de Hive, Airflow y Superset y el script que configura Superset.
4. Escribió los jobs PySpark (`analitica/etl`), el DAG, las consultas de los indicadores y las pruebas de `analitica/pruebas`.
5. Armó el conjunto de control y calculó a mano `esperado.json`, con el cálculo escrito en [conjunto de control](../analitica/datos/control/README.md).
6. Redactó los documentos de `docs/etapa2`.

Decisiones de diseño que propuso la herramienta: el corte por secuencia con `LOCK SHARE`, la publicación por cambio de ubicación de partición con diario y bandera, el bloqueo de consultas con `assert_true` en las vistas, el instante de creación para SCD2 y la política de cuarentena para dimensiones faltantes.

Verificaciones del grupo: alrededor del 75 % del código de la Etapa 2 se escribió con la herramienta. La arquitectura de la etapa sí la pensó el grupo, y el video de la entrega lo hizo el grupo a mano, sin usar IA.

### Contexto para asistentes de IA

Por recomendación del profesor en la revisión pasada, el repositorio tiene archivos `CLAUDE.md` ([raíz](../CLAUDE.md), [api/](../api/CLAUDE.md), [db/](../db/CLAUDE.md) y [analitica/](../analitica/CLAUDE.md)). Claude Code los lee al abrir el proyecto o al trabajar en esa carpeta. Tienen el mapa de componente, código y documento, los comandos, y las reglas que no se pueden romper (no tocar la API, no leer datos de pacientes, no sobrescribir el warehouse, qué pruebas correr después de cada cambio, commits sin coautoría de IA). Con eso la herramienta sabe dónde buscar antes de cambiar algo, y lo mismo sirve para quien llega nuevo al proyecto. El documento central que enlazan es [ARQUITECTURA.md](ARQUITECTURA.md).

### Optimización (E2-12)

Herramienta: Claude Code (Opus 5.5) con acceso al repositorio y a la pila local.

Qué hizo la herramienta:

1. Escribió el generador del conjunto de rendimiento (`analitica/rendimiento/generar.py`) y el script del experimento (`analitica/rendimiento/medir.py`), que saca del plan ejecutado los archivos, bytes y filas leídos y corta si las variantes no devuelven lo mismo.
2. Armó las dos variantes de la consulta (`analitica/rendimiento/consultas/`). La propuesta de poda de particiones ya estaba en el plan de la etapa.
3. Generó y cargó los 2.000.000 de citas, corrió las mediciones y redactó [optimizacion.md](etapa2/optimizacion.md) con los números obtenidos.
4. Agregó el predicado sobre `mes_atencion` a las cuatro consultas de `analitica/sql/indicadores/` y volvió a correr `test_control.py` y `test_ca6_superset.py`.

Qué verificó la herramienta: que las dos variantes devuelven las mismas filas en todas las corridas, que el plan de B tiene `PartitionFilters` y el de A no, y que la primera medición (un solo calentamiento) no era estable, por lo que se repitió con tres calentamientos y diez corridas.

Verificaciones del grupo: las mismas que se indican al principio de la sección Etapa 2.

## Relacionado

- [Plan de la Etapa 2](etapa2/PLAN.md)
- [Contrato técnico de la Etapa 1](etapa1/CONTRATO.md)
- [Optimización medida](etapa2/optimizacion.md)
- [Arquitectura](ARQUITECTURA.md)
- [Inicio](Inicio.md)

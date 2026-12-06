---
tags: [indice]
---

# MediCitas: Inicio

Punto de entrada a la documentación. Cada nota termina con una sección **Relacionado**, y Obsidian muestra en el panel de backlinks quién la enlaza. Para abrirla como vault: Obsidian → "Open folder as vault" → la raíz del repositorio.

Plataforma de citas médicas multiclínica (TEC, Arquitectura e Ingeniería de Datos). La Etapa 1 es el núcleo transaccional; la Etapa 2 agrega una capa analítica por lotes sobre el mismo sistema. Vista completa del sistema, componentes y conexiones: [Arquitectura](ARQUITECTURA.md). Cómo levantar todo: [README](../README.md). Repositorio: [ENLACE](../ENLACE.md).

## Etapa 1: Núcleo transaccional (OLTP)

| Nota | De qué trata |
|---|---|
| [Contrato técnico](etapa1/CONTRATO.md) | Pila, estructura, rutas y reparto acordados al empezar |
| [Diseño del modelo de datos](etapa1/diseno.md) | Diagrama ER, diccionario, 3FN y desnormalizaciones |
| [Multitenancy](etapa1/multitenancy.md) | Estrategia de aislamiento por clínica con RLS |
| [Concurrencia](etapa1/concurrencia.md) | Reserva concurrente, nivel de aislamiento, deadlock |
| [Identidad](etapa1/identidad.md) | Keycloak y cómo la identidad fija la clínica |
| [Caché de disponibilidad](etapa1/cache.md) | Redis, invalidación por versiones, medición |
| [Pruebas de la Etapa 1](etapa1/pruebas.md) | Informe y trazabilidad a requisitos e invariantes |

## Etapa 2: Capa analítica (OLAP)

Para ponerse al día: [Contexto](etapa2/CONTEXTO.md) y [Plan](etapa2/PLAN.md).

Un registro de punta a punta, en el orden en que viaja:

1. [Arquitectura](etapa2/arquitectura.md): servicios, volúmenes, cuentas y recursos.
2. [Extracción por lotes](etapa2/extraccion.md): versión de la cita, corte, checkpoint y lotes recuperables (E2-1 a E2-4).
3. [Transformación y DAG](etapa2/etl-y-dag.md): PySpark, cuarentena, deduplicación y Airflow (E2-5, E2-6).
4. [Modelo dimensional](etapa2/modelo.md): estrella, diccionario, particiones y SCD2 (E2-7).
5. [Publicación recuperable](etapa2/publicacion.md): idempotencia, diario y bloqueo (E2-8).
6. [Indicadores](etapa2/indicadores.md): fórmulas, Superset y caché (E2-9).
7. [Seguridad](etapa2/seguridad.md): privacidad, roles y RLS en Superset (E2-10).

Verificación y medición:

- [Pruebas de la Etapa 2](etapa2/pruebas.md): matriz requisito, prueba, evidencia (CA1 a CA8).
- [Conjunto de control](../analitica/datos/control/README.md): los lotes escritos a mano y el cálculo de los resultados esperados.
- [Optimización medida](etapa2/optimizacion.md): poda de particiones, con plan de ejecución y diez corridas por variante (E2-12).

## Entrega

- [Video de la Etapa 2](../video-demo-etapa-2.mp4)
- [Declaración de uso de IA](declaracion-ia.md)
- Contexto para asistentes de IA: [CLAUDE.md](../CLAUDE.md), [api](../api/CLAUDE.md), [db](../db/CLAUDE.md), [analitica](../analitica/CLAUDE.md)

## La pregunta de la defensa

> Si un registro se procesa dos veces o una ejecución falla y se repite, ¿los indicadores siguen siendo correctos?

La respuesta está repartida en tres notas: la versión por cita y el checkpoint en [Extracción](etapa2/extraccion.md), la deduplicación entre ejecuciones en [Transformación y DAG](etapa2/etl-y-dag.md) y el diario con bandera de bloqueo en [Publicación](etapa2/publicacion.md). Las pruebas que lo demuestran (CA3, CA4) están en [Pruebas de la Etapa 2](etapa2/pruebas.md).

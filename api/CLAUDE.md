# api/: API en Go (Etapa 1)

Contexto general en [../CLAUDE.md](../CLAUDE.md) y [../docs/ARQUITECTURA.md](../docs/ARQUITECTURA.md).

| Paquete | Qué hace | Documento |
|---|---|---|
| `cmd/api` | Punto de entrada del servidor HTTP | |
| `cmd/medircache` | Medición de la caché antes y después | [docs/etapa1/cache.md](../docs/etapa1/cache.md) |
| `internal/http` | Rutas, handlers y contrato `/api/v1` | [README.md](../README.md), [docs/etapa1/CONTRATO.md](../docs/etapa1/CONTRATO.md) |
| `internal/auth` | Validación del JWT de Keycloak (JWKS, `iss`, `aud`) | [docs/etapa1/identidad.md](../docs/etapa1/identidad.md) |
| `internal/identidad` | Del token a la clínica y el perfil de base | [docs/etapa1/identidad.md](../docs/etapa1/identidad.md), [docs/etapa1/multitenancy.md](../docs/etapa1/multitenancy.md) |
| `internal/keycloak` | Alta y baja de usuarios por la Admin REST API | [docs/etapa1/identidad.md](../docs/etapa1/identidad.md) |
| `internal/db` | Conexión con `medicitas_app`, `SET ROLE db_<perfil>` y `app.clinica_id` por transacción | [docs/etapa1/multitenancy.md](../docs/etapa1/multitenancy.md) |
| `internal/citas` | Reservar, cancelar, reprogramar, desenlace, con reintentos | [docs/etapa1/concurrencia.md](../docs/etapa1/concurrencia.md) |
| `internal/disponibilidad` | Cálculo de espacios libres | [docs/etapa1/cache.md](../docs/etapa1/cache.md) |
| `internal/cache` | Redis con invalidación por versiones | [docs/etapa1/cache.md](../docs/etapa1/cache.md) |
| `internal/errores` | Errores con código estable | [docs/etapa1/CONTRATO.md](../docs/etapa1/CONTRATO.md) |
| `pruebas/` | Pruebas de integración contra la pila real | [docs/etapa1/pruebas.md](../docs/etapa1/pruebas.md) |

Reglas:

- La Etapa 2 no cambia la API. La versión de la cita (`version`, `cambio_seq`) la pone un trigger de la base, no el código Go.
- El aislamiento lo garantiza RLS en la base; la API nunca toma `clinica_id` de la petición, siempre de la identidad.
- Pruebas: `docker compose exec api go test -count=1 ./...` con la pila arriba.

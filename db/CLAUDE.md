# db/: Scripts de inicialización de PostgreSQL

Contexto general en [../CLAUDE.md](../CLAUDE.md) y [../docs/ARQUITECTURA.md](../docs/ARQUITECTURA.md). Corren en orden, una sola vez, cuando el volumen `pgdata` está vacío. Para probar un cambio: `make limpiar && make arrancar`.

| Archivo | Qué hace | Documento |
|---|---|---|
| `00_roles.sh` | Dueño `medicitas_owner`, perfiles `db_*`, login `medicitas_app` | [docs/etapa1/multitenancy.md](../docs/etapa1/multitenancy.md) |
| `01_esquema.sql` | Tablas, llaves, restricciones | [docs/etapa1/diseno.md](../docs/etapa1/diseno.md) |
| `02_reglas.sql` | Triggers: máquina de estados de la cita, horario, sin solapes, sin borrado | [docs/etapa1/diseno.md](../docs/etapa1/diseno.md), [docs/etapa1/concurrencia.md](../docs/etapa1/concurrencia.md) |
| `03_seguridad.sql` | Permisos por perfil y políticas RLS por clínica | [docs/etapa1/multitenancy.md](../docs/etapa1/multitenancy.md) |
| `04_indices.sql` | Índices | [docs/etapa1/diseno.md](../docs/etapa1/diseno.md) |
| `05_semilla.sql` | **Generado** por `scripts/generar_semilla.py`. No editar a mano. | [README.md](../README.md) |
| `06_etl_rol.sh` | Cuenta `medicitas_etl` (Etapa 2) | [docs/etapa2/extraccion.md](../docs/etapa2/extraccion.md) |
| `07_etapa2.sql` | `cita.version`, `cita.cambio_seq`, trigger `cita_zz_version`, `profesional.actualizado_en`, `etl_tomar_corte()`, permisos y políticas de solo lectura para el ETL | [docs/etapa2/extraccion.md](../docs/etapa2/extraccion.md) |

Reglas:

- `07_etapa2.sql` rellena las citas de la semilla con la máquina de estados desactivada solo durante ese UPDATE; no repetir ese patrón en otro lado.
- `medicitas_etl` tiene permisos por columna. Una columna nueva no se agrega al ETL sin revisar [docs/etapa2/seguridad.md](../docs/etapa2/seguridad.md) (nada de datos de pacientes).
- Después de cualquier cambio: `make pruebas-etapa1` y `make control`.

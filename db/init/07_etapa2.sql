-- MediCitas · Etapa 2: versión de la cita, secuencia de cambios y lectura para el ETL.
-- Corre como superusuario (initdb): el relleno de las filas de la semilla necesita
-- saltarse RLS. Los objetos nuevos quedan a nombre de medicitas_owner.

-- ---------------------------------------------------------------
-- Versión por cita y secuencia global de cambios
-- version:        1 al crear, +1 en cada cambio confirmado de esa cita.
-- cambio_seq:     número único y creciente en toda la tabla; la extracción
--                 pide el rango (checkpoint, corte].
-- actualizado_en: hora del último cambio (solo informativa, no se usa de corte).
-- ---------------------------------------------------------------
SET ROLE medicitas_owner;
CREATE SEQUENCE cita_cambio_seq AS bigint;
ALTER TABLE cita
  ADD COLUMN version        integer,
  ADD COLUMN cambio_seq     bigint,
  ADD COLUMN actualizado_en timestamptz;
ALTER TABLE profesional
  ADD COLUMN actualizado_en timestamptz NOT NULL DEFAULT now();
RESET ROLE;

-- Relleno de las citas que dejó la semilla. Se desactiva la máquina de estados
-- solo durante este UPDATE porque varias ya están en estado final.
ALTER TABLE cita DISABLE TRIGGER cita_actualizar;
UPDATE cita c
   SET version = CASE WHEN c.estado = 'reservada' THEN 1 ELSE 2 END,
       cambio_seq = o.n,
       actualizado_en = coalesce(c.cerrada_en, c.creada_en)
  FROM (SELECT id, row_number() OVER (ORDER BY coalesce(cerrada_en, creada_en), id) AS n FROM cita) o
 WHERE o.id = c.id;
ALTER TABLE cita ENABLE TRIGGER cita_actualizar;
SELECT setval('cita_cambio_seq', coalesce((SELECT max(cambio_seq) FROM cita), 0) + 1, false);

SET ROLE medicitas_owner;
ALTER TABLE cita
  ALTER COLUMN version SET NOT NULL,
  ALTER COLUMN cambio_seq SET NOT NULL,
  ALTER COLUMN actualizado_en SET NOT NULL,
  ADD CONSTRAINT cita_version_positiva CHECK (version >= 1);
CREATE UNIQUE INDEX idx_cita_cambio_seq ON cita (cambio_seq);

-- El trigger corre después de los de validación (orden alfabético: cita_actualizar,
-- cita_insertar, cita_zz_version) y en la misma transacción de negocio, así que
-- crear, cancelar, reprogramar y registrar desenlace dejan versión nueva sin
-- cambiar nada en la API. SECURITY DEFINER para usar la secuencia sin dar
-- permisos sobre ella a los perfiles de la API.
CREATE FUNCTION cita_versionar() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    NEW.version := 1;
  ELSE
    NEW.version := OLD.version + 1;
  END IF;
  NEW.cambio_seq := nextval('cita_cambio_seq');
  NEW.actualizado_en := now();
  RETURN NEW;
END $$;

CREATE TRIGGER cita_zz_version BEFORE INSERT OR UPDATE ON cita
  FOR EACH ROW EXECUTE FUNCTION cita_versionar();

-- Profesional: fecha del último cambio de atributos (la usa la dimensión SCD2).
CREATE FUNCTION profesional_marcar_cambio() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.nombre, NEW.especialidad_id, NEW.activo) IS DISTINCT FROM (OLD.nombre, OLD.especialidad_id, OLD.activo) THEN
    NEW.actualizado_en := now();
  ELSE
    NEW.actualizado_en := OLD.actualizado_en;
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER profesional_cambio BEFORE UPDATE ON profesional
  FOR EACH ROW EXECUTE FUNCTION profesional_marcar_cambio();

-- ---------------------------------------------------------------
-- Corte consistente para la extracción.
-- LOCK SHARE espera a que confirmen o aborten las transacciones que ya
-- escribieron en cita (cada una tomó ROW EXCLUSIVE antes de pedir su número)
-- y frena las nuevas mientras se lee la secuencia. Al soltarlo, cualquier
-- escritura posterior recibe un número mayor que el corte.
-- Números de transacciones abortadas quedan como huecos: no se pierde nada.
-- ---------------------------------------------------------------
CREATE FUNCTION etl_tomar_corte()
RETURNS TABLE (corte bigint, tomado_en timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp SET lock_timeout = '15s' AS $$
BEGIN
  LOCK TABLE cita IN SHARE MODE;
  RETURN QUERY
    SELECT CASE WHEN s.is_called THEN s.last_value ELSE s.last_value - 1 END, clock_timestamp()
      FROM cita_cambio_seq s;
END $$;

REVOKE ALL ON FUNCTION etl_tomar_corte() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION etl_tomar_corte() TO medicitas_etl;

-- ---------------------------------------------------------------
-- Lectura del ETL: columnas analíticas solamente. Nada de pacientes,
-- notas, contactos, usuarios ni el texto libre del motivo de cancelación.
-- ---------------------------------------------------------------
GRANT SELECT (id, clinica_id, profesional_id, servicio_id, inicio, fin, estado,
              cita_origen_id, creada_en, cerrada_en, version, cambio_seq, actualizado_en)
  ON cita TO medicitas_etl;
GRANT SELECT (id, codigo, nombre, zona_horaria, activa) ON clinica TO medicitas_etl;
GRANT SELECT (id, clinica_id, nombre, especialidad_id, activo, actualizado_en) ON profesional TO medicitas_etl;
GRANT SELECT (id, clinica_id, nombre, duracion_min, especialidad_id, activo) ON servicio TO medicitas_etl;
GRANT SELECT (id, clinica_id, nombre) ON especialidad TO medicitas_etl;

-- RLS está forzado en esas tablas. La cuenta del ETL lee todas las clínicas
-- (la separación por clínica se aplica en Superset), solo con SELECT.
CREATE POLICY lectura_etl ON cita         FOR SELECT TO medicitas_etl USING (true);
CREATE POLICY lectura_etl ON clinica      FOR SELECT TO medicitas_etl USING (true);
CREATE POLICY lectura_etl ON profesional  FOR SELECT TO medicitas_etl USING (true);
CREATE POLICY lectura_etl ON servicio     FOR SELECT TO medicitas_etl USING (true);
CREATE POLICY lectura_etl ON especialidad FOR SELECT TO medicitas_etl USING (true);

RESET ROLE;

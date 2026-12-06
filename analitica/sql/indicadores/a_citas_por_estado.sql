-- Indicador a. Cantidad de citas por estado en el periodo.
-- Una fila por cita (grano del hecho), con su último estado confirmado.
-- 'reprogramada' es un estado propio: no se suma a canceladas.
-- Parámetros: ${db} ${clinica} ${desde} ${hasta} (fechas de atención en hora local, inclusivas).
SELECT CASE WHEN grouping(p.nombre) = 0 THEN 'profesional'
            WHEN grouping(s.nombre) = 0 THEN 'servicio'
            ELSE 'total' END                                   AS nivel,
       coalesce(p.nombre, s.nombre, 'Todas')                   AS grupo,
       h.estado                                                AS estado,
       count(*)                                                AS citas
  FROM ${db}.hechos_cita h
  JOIN ${db}.dim_clinica c     ON c.clinica_sk = h.clinica_sk
  JOIN ${db}.dim_profesional p ON p.profesional_sk = h.profesional_sk
  JOIN ${db}.dim_servicio s    ON s.servicio_sk = h.servicio_sk
  JOIN ${db}.dim_fecha f       ON f.fecha_sk = h.fecha_atencion_sk
 WHERE c.codigo = '${clinica}'
   AND f.fecha BETWEEN DATE '${desde}' AND DATE '${hasta}'
   AND h.mes_atencion BETWEEN substr('${desde}', 1, 7) AND substr('${hasta}', 1, 7)
 GROUP BY GROUPING SETS ((h.estado), (p.nombre, h.estado), (s.nombre, h.estado))
 ORDER BY nivel, grupo, estado

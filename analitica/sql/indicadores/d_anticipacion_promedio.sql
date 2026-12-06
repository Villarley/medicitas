-- Indicador d. Anticipación promedio de las reservas, en horas:
-- promedio de (inicio programado - creación) sobre citas no reprogramadas.
-- Una cita nacida de una reprogramación usa su propia fecha de creación.
-- avg de ninguna fila da NULL (sin datos).
SELECT CASE WHEN grouping(p.nombre) = 0 THEN 'profesional'
            WHEN grouping(s.nombre) = 0 THEN 'servicio'
            ELSE 'total' END                                   AS nivel,
       coalesce(p.nombre, s.nombre, 'Todas')                   AS grupo,
       count(CASE WHEN h.estado <> 'reprogramada' THEN 1 END)  AS citas_consideradas,
       avg(CASE WHEN h.estado <> 'reprogramada' THEN h.anticipacion_horas END) AS anticipacion_promedio_horas
  FROM ${db}.hechos_cita h
  JOIN ${db}.dim_clinica c     ON c.clinica_sk = h.clinica_sk
  JOIN ${db}.dim_profesional p ON p.profesional_sk = h.profesional_sk
  JOIN ${db}.dim_servicio s    ON s.servicio_sk = h.servicio_sk
  JOIN ${db}.dim_fecha f       ON f.fecha_sk = h.fecha_atencion_sk
 WHERE c.codigo = '${clinica}'
   AND f.fecha BETWEEN DATE '${desde}' AND DATE '${hasta}'
   AND h.mes_atencion BETWEEN substr('${desde}', 1, 7) AND substr('${hasta}', 1, 7)
 GROUP BY GROUPING SETS ((), (p.nombre), (s.nombre))
 ORDER BY nivel, grupo

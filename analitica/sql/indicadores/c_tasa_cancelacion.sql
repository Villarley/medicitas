-- Indicador c. Tasa de cancelación = canceladas / (reservadas + atendidas + ausentes + canceladas).
-- Las citas cuyo estado final es 'reprogramada' quedan fuera del numerador y del
-- denominador; la cita nueva que nace de la reprogramación sí cuenta con su propio estado.
SELECT CASE WHEN grouping(p.nombre) = 0 THEN 'profesional'
            WHEN grouping(s.nombre) = 0 THEN 'servicio'
            ELSE 'total' END                                   AS nivel,
       coalesce(p.nombre, s.nombre, 'Todas')                   AS grupo,
       sum(CASE WHEN h.estado = 'cancelada' THEN 1 ELSE 0 END) AS canceladas,
       sum(CASE WHEN h.estado <> 'reprogramada' THEN 1 ELSE 0 END) AS base,
       sum(CASE WHEN h.estado = 'cancelada' THEN 1 ELSE 0 END)
         / nullif(sum(CASE WHEN h.estado <> 'reprogramada' THEN 1 ELSE 0 END), 0) AS tasa_cancelacion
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

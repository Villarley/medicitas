-- Indicador b. Tasa de ausentismo = ausentes / (atendidas + ausentes).
-- Solo cuentan citas con desenlace. Sin desenlaces en el periodo, el resultado
-- es NULL (sin datos), nunca 0.
SELECT CASE WHEN grouping(p.nombre) = 0 THEN 'profesional'
            WHEN grouping(s.nombre) = 0 THEN 'servicio'
            ELSE 'total' END                                   AS nivel,
       coalesce(p.nombre, s.nombre, 'Todas')                   AS grupo,
       sum(CASE WHEN h.estado = 'ausente' THEN 1 ELSE 0 END)   AS ausentes,
       sum(CASE WHEN h.estado IN ('atendida', 'ausente') THEN 1 ELSE 0 END) AS con_desenlace,
       sum(CASE WHEN h.estado = 'ausente' THEN 1 ELSE 0 END)
         / nullif(sum(CASE WHEN h.estado IN ('atendida', 'ausente') THEN 1 ELSE 0 END), 0) AS tasa_ausentismo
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

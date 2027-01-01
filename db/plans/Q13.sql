EXPLAIN QUERY PLAN
-- How do wells compare on this Beta result at the same bar close?
SELECT d.well, t.short_name AS tag, s.close_ts, :formula AS formula_id,
       CASE :formula
           WHEN 'B01' THEN s.rsi_fast WHEN 'B02' THEN s.rsi_slow
           WHEN 'B03' THEN s.rolling_delta WHEN 'B04' THEN s.resistance_band
           WHEN 'B05' THEN s.kalman_speed WHEN 'B06' THEN s.band_speed
           WHEN 'B07' THEN s.move_size WHEN 'B08' THEN s.band_rarity
           WHEN 'B09' THEN s.fade_check WHEN 'B10' THEN s.is_frozen
           WHEN 'B11' THEN s.needs_attention ELSE (
             SELECT e.value FROM beta_extra e WHERE e.tag_id=s.tag_id AND e.bar_type=s.bar_type
             AND e.model_ver=s.model_ver AND e.close_ts=s.close_ts AND e.formula_id=:formula
           )
       END AS result, s.signal_status
FROM tag t
JOIN device d ON d.device_id = t.device_id
LEFT JOIN signal_state s ON s.tag_id = t.tag_id AND s.bar_type = 'TIME_15M'
  AND s.model_ver = 'beta-1' AND s.close_ts = :at
WHERE t.short_name = :tag AND d.well IS NOT NULL AND t.source = 'field'
ORDER BY d.well

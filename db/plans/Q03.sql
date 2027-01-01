EXPLAIN QUERY PLAN
-- How did this Beta result change alongside the actual reading?
SELECT s.close_ts, b.close AS reading, :formula AS formula_id,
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
FROM signal_state s
JOIN event_bar b ON b.tag_id = s.tag_id AND b.bar_type = s.bar_type AND b.close_ts = s.close_ts
WHERE s.tag_id = (SELECT tag_id FROM well_tag WHERE well = :well AND short_name = :tag)
  AND s.bar_type = 'TIME_15M' AND s.model_ver = 'beta-1'
  AND s.close_ts > :start AND s.close_ts <= :end
ORDER BY s.close_ts

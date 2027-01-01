EXPLAIN QUERY PLAN
-- Which field readings have met the 1 in 500 attention rule for 30 minutes?
SELECT d.well, d.device_id, d.name AS asset, t.short_name AS tag, s.close_ts,
       s.band_rarity, s.resistance_band, s.kalman_speed, s.needs_attention
FROM signal_state s
JOIN tag t ON t.tag_id = s.tag_id
JOIN device d ON d.device_id = t.device_id
WHERE s.model_ver = 'beta-1' AND s.bar_type = 'TIME_15M'
  AND s.close_ts = (SELECT MAX(close_ts) FROM signal_state WHERE model_ver = 'beta-1' AND bar_type = 'TIME_15M')
  AND s.needs_attention = 1 AND s.signal_status = 'LIVE'
  AND t.source = 'field'
ORDER BY s.band_rarity DESC, s.tag_id

EXPLAIN QUERY PLAN
-- Which tags are still reporting a value unchanged for at least three hours?
SELECT d.well, d.name AS asset, t.short_name AS tag, b.close AS reading, s.close_ts
FROM signal_state s
JOIN tag t ON t.tag_id = s.tag_id
JOIN device d ON d.device_id = t.device_id
JOIN event_bar b ON b.tag_id = s.tag_id AND b.bar_type = s.bar_type AND b.close_ts = s.close_ts
WHERE s.model_ver = 'beta-1' AND s.bar_type = 'TIME_15M'
  AND s.close_ts = (SELECT MAX(close_ts) FROM signal_state WHERE model_ver = 'beta-1' AND bar_type = 'TIME_15M')
  AND s.is_frozen = 1 AND s.signal_status = 'FROZEN'
ORDER BY d.device_id, t.short_name

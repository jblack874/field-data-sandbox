EXPLAIN QUERY PLAN
-- Which readings reached this well's history late, and by how much?
SELECT t.short_name AS tag, r.event_ts, r.arrival_ts, r.arrival_ts - r.event_ts AS delay_ms
FROM well_tag t CROSS JOIN raw_reading r
WHERE t.well = :well AND r.tag_id = t.tag_id AND r.event_ts >= :start AND r.event_ts < :end AND r.arrival_ts > r.event_ts
ORDER BY delay_ms DESC, r.event_ts, t.short_name

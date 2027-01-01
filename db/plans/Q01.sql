EXPLAIN QUERY PLAN
-- What was the last available reading for each tag on this well, and how old was it?
SELECT t.well, t.device_id, t.short_name AS tag, t.unit, r.event_ts, r.arrival_ts,
       r.value_num, r.value_text, :at - r.event_ts AS age_ms
FROM well_tag t
LEFT JOIN raw_reading r ON r.tag_id = t.tag_id AND r.event_ts = (
    SELECT MAX(v.event_ts) FROM raw_reading v
    WHERE v.tag_id = t.tag_id AND v.event_ts <= :at AND v.arrival_ts <= :at
)
WHERE t.well = :well
ORDER BY t.device_id, t.short_name

EXPLAIN QUERY PLAN
-- At each reading, what was the newest value of the second tag already on hand and within its age limit?
-- The pair of tag IDs is resolved once. Each lookup goes backwards through the tag's time index.
WITH pair AS MATERIALIZED (
    SELECT a.tag_id AS left_id, b.tag_id AS right_id
    FROM well_tag a CROSS JOIN well_tag b
    WHERE a.well = :well AND a.short_name = :tag
      AND b.well = :well AND b.short_name = :other
)
SELECT a.event_ts, a.value_num, a.value_text, b.event_ts AS other_ts, b.arrival_ts AS other_arrival_ts,
       b.value_num AS other_value, b.value_text AS other_text, a.event_ts - b.event_ts AS age_ms
FROM pair p
CROSS JOIN raw_reading a
LEFT JOIN raw_reading b ON b.tag_id = p.right_id AND b.event_ts = (
    SELECT MAX(r.event_ts) FROM raw_reading r
    WHERE r.tag_id = p.right_id AND r.event_ts BETWEEN a.event_ts - :max_age_ms AND a.event_ts
      AND r.arrival_ts <= a.event_ts
)
WHERE a.tag_id=p.left_id AND a.event_ts >= :start AND a.event_ts < :end
ORDER BY a.event_ts

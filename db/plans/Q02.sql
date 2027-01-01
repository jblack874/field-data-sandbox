EXPLAIN QUERY PLAN
-- Which readings were recorded for this tag during this period?
SELECT r.event_ts, r.arrival_ts, r.value_num, r.value_text, r.quality
FROM raw_reading r
WHERE r.tag_id = (SELECT tag_id FROM well_tag WHERE well = :well AND short_name = :tag)
  AND r.event_ts >= :start AND r.event_ts < :end
ORDER BY r.event_ts

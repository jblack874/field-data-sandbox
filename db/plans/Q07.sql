EXPLAIN QUERY PLAN
-- When was this tag missing, including gaps at either end of the period?
WITH slots AS (
    SELECT DISTINCT event_ts - MOD(event_ts, 900000) AS stamp
    FROM raw_reading
    WHERE tag_id = (SELECT tag_id FROM well_tag WHERE well = :well AND short_name = :tag)
      AND event_ts >= :start AND event_ts < :end
    UNION ALL SELECT :start - 900000
    UNION ALL SELECT :end
), pairs AS (
    SELECT LAG(stamp) OVER (ORDER BY stamp) + 900000 AS gap_start, stamp AS gap_end FROM slots
)
SELECT gap_start, gap_end, (gap_end - gap_start) / 900000 AS missing_count
FROM pairs WHERE gap_end > gap_start
ORDER BY missing_count DESC, gap_start

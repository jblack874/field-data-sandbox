EXPLAIN QUERY PLAN
-- What share of each day's expected readings arrived on this well, by tag?
WITH RECURSIVE days(day_start) AS (
    SELECT :start - MOD(:start, 86400000)
    UNION ALL SELECT day_start + 86400000 FROM days WHERE day_start + 86400000 < :end
), spans AS (
    SELECT day_start, CASE WHEN day_start < :start THEN :start ELSE day_start END AS lo,
           CASE WHEN day_start + 86400000 > :end THEN :end ELSE day_start + 86400000 END AS hi
    FROM days
), counts AS MATERIALIZED (
    SELECT t.short_name AS tag, s.day_start, (s.hi - s.lo) / 900000 AS expected,
           (SELECT COUNT(DISTINCT CAST(r.event_ts / 900000 AS INTEGER))
            FROM raw_reading r WHERE r.tag_id = t.tag_id AND r.event_ts >= s.lo AND r.event_ts < s.hi) AS present
    FROM well_tag t CROSS JOIN spans s WHERE t.well = :well
)
SELECT tag, day_start, expected, present, 1.0 * present / expected AS share
FROM counts ORDER BY tag, day_start

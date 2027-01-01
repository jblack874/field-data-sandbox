EXPLAIN QUERY PLAN
-- Which 15-minute bars disagree with a fresh build from the raw readings? A clean load returns no rows.
WITH RECURSIVE slots(slot) AS (
    SELECT :start
    UNION ALL SELECT slot + 900000 FROM slots WHERE slot + 900000 < :end
), rebuilt AS (
    SELECT t.tag_id, g.slot, COUNT(r.value_num) AS n,
           MIN(r.event_ts) AS first_ts, MAX(r.event_ts) AS last_ts,
           MIN(r.value_num) AS lo, MAX(r.value_num) AS hi, AVG(r.value_num) AS average
    FROM tag t CROSS JOIN slots g
    LEFT JOIN raw_reading r ON r.tag_id = t.tag_id
        AND r.event_ts >= g.slot AND r.event_ts < g.slot + 900000 AND r.value_num IS NOT NULL
    WHERE t.kind = 'num'
    GROUP BY t.tag_id, g.slot
)
SELECT a.tag_id, a.slot AS open_ts, a.n AS raw_count, b.reading_count AS stored_count,
       first_read.value_num AS raw_open, b.open AS stored_open, last_read.value_num AS raw_close, b.close AS stored_close,
       a.lo AS raw_low, b.low AS stored_low, a.hi AS raw_high, b.high AS stored_high,
       a.average AS raw_mean, b.mean AS stored_mean
FROM rebuilt a
LEFT JOIN event_bar b ON b.tag_id = a.tag_id AND b.bar_type = 'TIME_15M' AND b.close_ts = a.slot + 900000
LEFT JOIN raw_reading first_read ON first_read.tag_id = a.tag_id AND first_read.event_ts = a.first_ts
LEFT JOIN raw_reading last_read ON last_read.tag_id = a.tag_id AND last_read.event_ts = a.last_ts
WHERE b.tag_id IS NULL OR b.open_ts <> a.slot OR b.reading_count <> a.n
   OR b.missing_count <> CASE WHEN a.n = 0 THEN 1 ELSE 0 END
   OR first_read.value_num IS DISTINCT FROM b.open OR last_read.value_num IS DISTINCT FROM b.close
   OR a.lo IS DISTINCT FROM b.low OR a.hi IS DISTINCT FROM b.high
   OR (a.average IS NULL AND b.mean IS NOT NULL) OR (a.average IS NOT NULL AND b.mean IS NULL)
   OR ABS(a.average - b.mean) > 1e-9
ORDER BY a.tag_id, a.slot

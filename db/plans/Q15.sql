EXPLAIN QUERY PLAN
-- What were the low, high, average, reading count and missing slots by hour or day?
SELECT open_ts - MOD(open_ts, :period_ms) AS period_start,
       MIN(low) AS low, MAX(high) AS high,
       SUM(mean * reading_count) / NULLIF(SUM(reading_count), 0) AS average,
       SUM(reading_count) AS readings, SUM(missing_count) AS missing
FROM event_bar
WHERE tag_id = (SELECT tag_id FROM well_tag WHERE well = :well AND short_name = :tag)
  AND bar_type = 'TIME_15M' AND close_ts > :start AND close_ts <= :end
GROUP BY open_ts - MOD(open_ts, :period_ms)
ORDER BY period_start

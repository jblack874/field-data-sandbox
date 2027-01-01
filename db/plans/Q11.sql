EXPLAIN QUERY PLAN
-- By month, how many big moves recovered by half, and how long did the completed recoveries take?
WITH moves AS (
    SELECT s.tag_id, s.close_ts, p.close AS before_move, b.close AS after_move
    FROM signal_state s
    JOIN event_bar b ON b.tag_id = s.tag_id AND b.bar_type = s.bar_type AND b.close_ts = s.close_ts
    JOIN event_bar p ON p.tag_id = s.tag_id AND p.bar_type = s.bar_type AND p.close_ts = s.close_ts - 900000
    WHERE s.tag_id = (SELECT tag_id FROM well_tag WHERE well = :well AND short_name = :tag)
      AND s.bar_type = 'TIME_15M' AND s.model_ver = 'beta-1'
      AND s.close_ts > :start AND s.close_ts <= :end AND p.close IS NOT NULL AND b.close <> p.close
      AND ABS(s.move_size) >= :sizes
), recoveries AS (
    SELECT m.*, (
        SELECT MIN(v.close_ts) FROM event_bar v
        WHERE v.tag_id = m.tag_id AND v.bar_type = 'TIME_15M'
          AND v.close_ts > m.close_ts AND v.close_ts <= :end
          AND (v.close IS NULL OR (v.close - m.after_move) / (m.before_move - m.after_move) >= 0.5)
    ) AS first_hit
    FROM moves m
)
SELECT strftime('%Y-%m', m.close_ts / 1000, 'unixepoch') AS move_month,
       COUNT(*) AS moves, COUNT(b.close_ts) AS recovered,
       AVG((b.close_ts - m.close_ts) / 60000.0) AS mean_minutes_to_half
FROM recoveries m LEFT JOIN event_bar b
  ON b.tag_id = m.tag_id AND b.bar_type = 'TIME_15M' AND b.close_ts = m.first_hit AND b.close IS NOT NULL
GROUP BY strftime('%Y-%m', m.close_ts / 1000, 'unixepoch')
ORDER BY move_month

EXPLAIN QUERY PLAN
-- How does this tag compare with the previous period of equal length?
WITH periods AS (
    SELECT AVG(CASE WHEN event_ts >= :start THEN value_num END) AS recent_mean,
           AVG(CASE WHEN event_ts < :start THEN value_num END) AS earlier_mean,
           COUNT(CASE WHEN event_ts >= :start THEN value_num END) AS recent_count,
           COUNT(CASE WHEN event_ts < :start THEN value_num END) AS earlier_count
    FROM raw_reading
    WHERE tag_id = (SELECT tag_id FROM well_tag WHERE well = :well AND short_name = :tag)
      AND event_ts >= :start - (:end - :start) AND event_ts < :end
)
SELECT recent_mean, earlier_mean, recent_mean - earlier_mean AS change, recent_count, earlier_count
FROM periods

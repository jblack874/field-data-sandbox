-- DRAFT. Optional features only. Skip this file on Render.
-- Use only where the installed TimescaleDB edition supports both features.
ALTER TABLE raw_reading SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'tag_id',
    timescaledb.compress_orderby = 'event_ts DESC'
);

CREATE MATERIALIZED VIEW IF NOT EXISTS beta_hour
WITH (timescaledb.continuous) AS
SELECT tag_id, time_bucket(3600000::bigint, event_ts) AS hour_start,
       min(value_num) AS low, max(value_num) AS high, avg(value_num) AS mean,
       count(value_num) AS readings
FROM raw_reading
WHERE value_num IS NOT NULL
GROUP BY tag_id, time_bucket(3600000::bigint, event_ts)
WITH NO DATA;

-- The first refresh is manual. No automatic jobs are installed.
CALL refresh_continuous_aggregate('beta_hour', NULL, NULL);

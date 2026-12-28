-- Row count by device and channel
SELECT
    device_id,
    channel,
    COUNT(*) AS reading_rows
FROM SCADA_READING
GROUP BY device_id, channel
ORDER BY device_id, channel;

-- Duplicate check on primary key
SELECT
    device_id,
    channel,
    field_id,
    reading_time,
    COUNT(*) AS dup_count
FROM SCADA_READING
GROUP BY device_id, channel, field_id, reading_time
HAVING COUNT(*) > 1;

-- First and last reading timestamp per device and channel
SELECT
    device_id,
    channel,
    MIN(reading_time) AS first_time,
    MAX(reading_time) AS last_time
FROM SCADA_READING
GROUP BY device_id, channel
ORDER BY device_id, channel;

-- Percent missing by field (loaded with neither a number nor text)
SELECT
    device_id,
    channel,
    field_id,
    COUNT(*) AS total_rows,
    SUM(CASE WHEN num_value IS NULL AND text_value IS NULL THEN 1 ELSE 0 END) AS missing_rows,
    ROUND(
        100.0 * SUM(CASE WHEN num_value IS NULL AND text_value IS NULL THEN 1 ELSE 0 END)
        / NULLIF(COUNT(*), 0),
        4
    ) AS pct_missing
FROM SCADA_READING
GROUP BY device_id, channel, field_id
ORDER BY device_id, channel, field_id;

-- Longest gap between rows in minutes by device and channel
WITH ordered_times AS (
    SELECT
        device_id,
        channel,
        reading_time,
        LAG(reading_time) OVER (PARTITION BY device_id, channel ORDER BY reading_time) AS prev_time
    FROM SCADA_READING
    GROUP BY device_id, channel, reading_time
)
SELECT
    device_id,
    channel,
    NVL(
        MAX(
            (CAST(reading_time AS DATE) - CAST(prev_time AS DATE)) * 1440.0
        ),
        0
    ) AS longest_gap_minutes
FROM ordered_times
WHERE prev_time IS NOT NULL
GROUP BY device_id, channel
ORDER BY device_id, channel;

EXPLAIN QUERY PLAN
-- Which alarms were open at this time, and for how long?
SELECT d.well, d.name AS asset, t.short_name AS tag, a.rule_name, a.opened_ts,
       :at - a.opened_ts AS open_ms, a.reason
FROM alarm_event a
JOIN tag t ON t.tag_id = a.tag_id
JOIN device d ON d.device_id = t.device_id
WHERE a.opened_ts <= :at AND (a.closed_ts IS NULL OR a.closed_ts > :at)
ORDER BY a.opened_ts, a.event_id

EXPLAIN QUERY PLAN
-- At the last load, how many rows and bytes did each table use, and what was its latest timestamp?
SELECT name, row_count, newest_ts, bytes FROM table_stats ORDER BY name

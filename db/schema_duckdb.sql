-- DRAFT for DuckDB. Run from the directory containing parquet/ and keep it as the working directory.
-- Export one Parquet file per table with the SQLite column names, millisecond integers and nullable results.
-- An empty table still needs its column types in an empty Parquet file.
CREATE OR REPLACE VIEW device AS SELECT * FROM read_parquet('parquet/device.parquet');
CREATE OR REPLACE VIEW tag AS SELECT * FROM read_parquet('parquet/tag.parquet');
CREATE OR REPLACE VIEW raw_reading AS SELECT * FROM read_parquet('parquet/raw_reading.parquet');
CREATE OR REPLACE VIEW event_bar AS SELECT * FROM read_parquet('parquet/event_bar.parquet');
CREATE OR REPLACE VIEW model_params AS SELECT * FROM read_parquet('parquet/model_params.parquet');
CREATE OR REPLACE VIEW signal_state AS SELECT * FROM read_parquet('parquet/signal_state.parquet');
CREATE OR REPLACE VIEW beta_extra AS SELECT * FROM read_parquet('parquet/beta_extra.parquet');
CREATE OR REPLACE VIEW checkpoint AS SELECT * FROM read_parquet('parquet/checkpoint.parquet');
CREATE OR REPLACE VIEW alarm_event AS SELECT * FROM read_parquet('parquet/alarm_event.parquet');
CREATE OR REPLACE VIEW table_stats AS SELECT * FROM read_parquet('parquet/table_stats.parquet');
CREATE OR REPLACE VIEW well_tag AS
SELECT DISTINCT w.well, t.*, d.name AS device_name
FROM device w
JOIN device d ON d.well = w.well OR d.device_type = 'TST'
    OR d.device_id = CASE WHEN w.well <= 8 THEN 30001 WHEN w.well <= 17 THEN 30002 ELSE 30003 END
JOIN tag t ON t.device_id = d.device_id
WHERE w.well IS NOT NULL AND w.device_type IN ('POC','MTR');

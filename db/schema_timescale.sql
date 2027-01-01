-- DRAFT for PostgreSQL 18 with TimescaleDB. Run in a new database.
-- Keep the same integer UTC milliseconds and nullable results as the laptop database.
-- Only ordinary tables, hypertables, indexes and a view are required.
CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TABLE IF NOT EXISTS device (
    device_id bigint PRIMARY KEY, device_type text NOT NULL, name text NOT NULL,
    well integer, compressor_id bigint
);
CREATE TABLE IF NOT EXISTS tag (
    tag_id bigint PRIMARY KEY, device_id bigint NOT NULL REFERENCES device,
    field_id text NOT NULL, short_name text NOT NULL, title text NOT NULL, unit text,
    kind text NOT NULL CHECK (kind IN ('num','bool','cat')),
    source text NOT NULL DEFAULT 'field' CHECK (source IN ('field','beta_test')),
    interval_s integer NOT NULL DEFAULT 900, UNIQUE (device_id, field_id)
);
CREATE TABLE IF NOT EXISTS raw_reading (
    tag_id bigint NOT NULL REFERENCES tag, event_ts bigint NOT NULL, arrival_ts bigint NOT NULL,
    value_num double precision, value_text text, quality text NOT NULL DEFAULT 'GOOD',
    PRIMARY KEY (tag_id,event_ts)
);
CREATE TABLE IF NOT EXISTS event_bar (
    tag_id bigint NOT NULL REFERENCES tag, bar_type text NOT NULL,
    close_ts bigint NOT NULL, bar_id text NOT NULL, open_ts bigint NOT NULL,
    open double precision, high double precision, low double precision, close double precision,
    mean double precision, reading_count integer NOT NULL DEFAULT 0, missing_count integer NOT NULL DEFAULT 0,
    quantity double precision, complete smallint NOT NULL DEFAULT 1,
    PRIMARY KEY (tag_id,bar_type,close_ts), UNIQUE (bar_id,close_ts)
);
CREATE TABLE IF NOT EXISTS model_params (
    model_ver text NOT NULL, asset_class text NOT NULL, params jsonb NOT NULL, active smallint NOT NULL DEFAULT 1,
    created_ts bigint NOT NULL, PRIMARY KEY (model_ver,asset_class)
);
CREATE TABLE IF NOT EXISTS signal_state (
    tag_id bigint NOT NULL REFERENCES tag, bar_type text NOT NULL, model_ver text NOT NULL,
    close_ts bigint NOT NULL, bar_id text,
    rsi_fast double precision, rsi_slow double precision, rolling_delta double precision,
    resistance_band double precision, kalman_speed double precision, move_size double precision,
    band_rarity double precision, band_speed double precision,
    fade_check smallint, is_frozen smallint, needs_attention smallint,
    signal_status text NOT NULL DEFAULT 'LIVE'
        CHECK (signal_status IN ('LIVE','BRIEF_GAP','NO_SIGNAL','EXPECTED_DOWN','FROZEN')),
    warm smallint NOT NULL DEFAULT 0, PRIMARY KEY (tag_id,bar_type,model_ver,close_ts)
);
CREATE TABLE IF NOT EXISTS beta_extra (
    tag_id bigint NOT NULL REFERENCES tag, bar_type text NOT NULL, model_ver text NOT NULL,
    close_ts bigint NOT NULL, formula_id text NOT NULL, value double precision,
    PRIMARY KEY (tag_id,bar_type,model_ver,close_ts,formula_id)
);
CREATE TABLE IF NOT EXISTS checkpoint (
    tag_id bigint NOT NULL REFERENCES tag, bar_type text NOT NULL, model_ver text NOT NULL,
    last_close_ts bigint NOT NULL, state_json jsonb NOT NULL, saved_ts bigint NOT NULL,
    PRIMARY KEY (tag_id,bar_type,model_ver)
);
CREATE TABLE IF NOT EXISTS alarm_event (
    event_id text PRIMARY KEY, tag_id bigint NOT NULL REFERENCES tag, rule_name text NOT NULL,
    state text NOT NULL, opened_ts bigint NOT NULL, closed_ts bigint, acknowledged_ts bigint, reason text NOT NULL
);
CREATE TABLE IF NOT EXISTS table_stats (
    name text PRIMARY KEY, row_count bigint NOT NULL, newest_ts bigint, bytes bigint
);

-- The time column belongs in every unique key on a hypertable.
SELECT create_hypertable('raw_reading','event_ts',chunk_time_interval => 86400000::bigint,if_not_exists => true);
SELECT create_hypertable('event_bar','close_ts',chunk_time_interval => 604800000::bigint,if_not_exists => true);
SELECT create_hypertable('signal_state','close_ts',chunk_time_interval => 604800000::bigint,if_not_exists => true);
SELECT create_hypertable('beta_extra','close_ts',chunk_time_interval => 604800000::bigint,if_not_exists => true);

CREATE INDEX IF NOT EXISTS ix_signal_rare ON signal_state(model_ver, close_ts, band_rarity);
CREATE INDEX IF NOT EXISTS ix_alarm_open ON alarm_event(closed_ts, opened_ts);
CREATE INDEX IF NOT EXISTS ix_late_tag_time ON raw_reading(tag_id,event_ts,arrival_ts) WHERE arrival_ts > event_ts;

CREATE OR REPLACE VIEW well_tag AS
SELECT DISTINCT w.well, t.*, d.name AS device_name
FROM device w
JOIN device d ON d.well = w.well OR d.device_type = 'TST'
    OR d.device_id = CASE WHEN w.well <= 8 THEN 30001 WHEN w.well <= 17 THEN 30002 ELSE 30003 END
JOIN tag t ON t.device_id = d.device_id
WHERE w.well IS NOT NULL AND w.device_type IN ('POC','MTR');

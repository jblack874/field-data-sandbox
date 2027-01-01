-- Field Data Sandbox, beta tables. SQLite version: runs on a laptop, no server needed.
-- All times are whole milliseconds since 1970 in UTC, the same as the API. A missing value is NULL, never 0.

CREATE TABLE IF NOT EXISTS device (
    device_id     INTEGER PRIMARY KEY,
    device_type   TEXT    NOT NULL,               -- MTR, POC, CMP or TST (beta test bench)
    name          TEXT    NOT NULL,
    well          INTEGER,
    compressor_id INTEGER
);

CREATE TABLE IF NOT EXISTS tag (
    tag_id     INTEGER PRIMARY KEY,
    device_id  INTEGER NOT NULL REFERENCES device (device_id),
    field_id   TEXT    NOT NULL,                  -- F7
    short_name TEXT    NOT NULL,                  -- TP, the name used in formulas
    title      TEXT    NOT NULL,                  -- Tubing Pressure
    unit       TEXT,
    kind       TEXT    NOT NULL CHECK (kind IN ('num', 'bool', 'cat')),
    source     TEXT    NOT NULL DEFAULT 'field' CHECK (source IN ('field', 'beta_test')),
    interval_s INTEGER NOT NULL DEFAULT 900,
    UNIQUE (device_id, field_id)
);

CREATE TABLE IF NOT EXISTS raw_reading (
    tag_id     INTEGER NOT NULL REFERENCES tag (tag_id),
    event_ts   INTEGER NOT NULL,                  -- when it was measured
    arrival_ts INTEGER NOT NULL,                  -- when we received it
    value_num  REAL,
    value_text TEXT,
    quality    TEXT    NOT NULL DEFAULT 'GOOD',
    PRIMARY KEY (tag_id, event_ts)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS event_bar (
    tag_id        INTEGER NOT NULL REFERENCES tag (tag_id),
    bar_type      TEXT    NOT NULL,               -- TIME_15M or VOLUME_10MCF
    close_ts      INTEGER NOT NULL,
    bar_id        TEXT    NOT NULL,        -- built from tag, bar type, open and close, so a replay gives the same id
    open_ts       INTEGER NOT NULL,
    open          REAL, high REAL, low REAL, close REAL, mean REAL,
    reading_count INTEGER NOT NULL DEFAULT 0,
    missing_count INTEGER NOT NULL DEFAULT 0,
    quantity      REAL,
    complete      INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (tag_id, bar_type, close_ts)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS model_params (
    model_ver   TEXT    NOT NULL,                 -- beta-1
    asset_class TEXT    NOT NULL,                 -- ALL, MTR, POC or CMP
    params      TEXT    NOT NULL,                 -- JSON: fast, slow, smooth, window, agility, restart
    active      INTEGER NOT NULL DEFAULT 1,
    created_ts  INTEGER NOT NULL,
    PRIMARY KEY (model_ver, asset_class)
);

CREATE TABLE IF NOT EXISTS signal_state (
    tag_id          INTEGER NOT NULL REFERENCES tag (tag_id),
    bar_type        TEXT    NOT NULL,
    model_ver       TEXT    NOT NULL,
    close_ts        INTEGER NOT NULL,
    bar_id          TEXT,
    rsi_fast        REAL, rsi_slow REAL, rolling_delta REAL, resistance_band REAL,
    kalman_speed    REAL, move_size REAL, band_rarity REAL,
    band_speed REAL, fade_check INTEGER, is_frozen INTEGER, needs_attention INTEGER,
    signal_status   TEXT    NOT NULL DEFAULT 'LIVE'
                    CHECK (signal_status IN ('LIVE', 'BRIEF_GAP', 'NO_SIGNAL', 'EXPECTED_DOWN', 'FROZEN')),
    warm            INTEGER NOT NULL DEFAULT 0,   -- 0 until there is enough history to trust the row
    PRIMARY KEY (tag_id, bar_type, model_ver, close_ts)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS checkpoint (
    tag_id        INTEGER NOT NULL,
    bar_type      TEXT    NOT NULL,
    model_ver     TEXT    NOT NULL,
    last_close_ts INTEGER NOT NULL,               -- skip any bar at or before this one
    state_json    TEXT    NOT NULL,
    saved_ts      INTEGER NOT NULL,
    PRIMARY KEY (tag_id, bar_type, model_ver)
);

CREATE TABLE IF NOT EXISTS alarm_event (
    event_id        TEXT PRIMARY KEY,
    tag_id          INTEGER NOT NULL REFERENCES tag (tag_id),
    rule_name       TEXT    NOT NULL,
    state           TEXT    NOT NULL,
    opened_ts       INTEGER NOT NULL,
    closed_ts       INTEGER,
    acknowledged_ts INTEGER,
    reason          TEXT    NOT NULL
);


CREATE INDEX IF NOT EXISTS ix_signal_rare ON signal_state (model_ver, bar_type, close_ts, band_rarity);
CREATE INDEX IF NOT EXISTS ix_alarm_open ON alarm_event (closed_ts, opened_ts);

CREATE TABLE IF NOT EXISTS table_stats (
    name TEXT PRIMARY KEY, row_count INTEGER NOT NULL, newest_ts INTEGER, bytes INTEGER
);
-- One physical row per closing time. The view permits a named formula
-- lookup without storing the same keys once per indicator.
CREATE TABLE IF NOT EXISTS beta_wide(
 tag_id INTEGER, bar_type TEXT, model_ver TEXT, close_ts INTEGER,
 B12 REAL, B13 REAL, B14 REAL, B15 REAL, B16 REAL, B17 REAL, B19 REAL, B20 REAL, B21 REAL, B22 REAL, B23 REAL, B24 REAL, B25 REAL, B26 REAL, B27 REAL, B28 REAL, B29 REAL, B30 REAL, B31 REAL, B32 REAL, B33 REAL, B34 REAL, B35 REAL, B36 REAL, B37 REAL, B38 REAL,
 PRIMARY KEY(tag_id,bar_type,model_ver,close_ts)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS beta_ids(formula_id TEXT PRIMARY KEY);
INSERT OR IGNORE INTO beta_ids VALUES ('B12'), ('B13'), ('B14'), ('B15'), ('B16'), ('B17'), ('B19'), ('B20'), ('B21'), ('B22'), ('B23'), ('B24'), ('B25'), ('B26'), ('B27'), ('B28'), ('B29'), ('B30'), ('B31'), ('B32'), ('B33'), ('B34'), ('B35'), ('B36'), ('B37'), ('B38');
DROP VIEW IF EXISTS beta_extra;
CREATE VIEW beta_extra AS
 SELECT s.tag_id,s.bar_type,s.model_ver,s.close_ts,i.formula_id,CASE i.formula_id
 WHEN 'B12' THEN s.B12
 WHEN 'B13' THEN s.B13
 WHEN 'B14' THEN s.B14
 WHEN 'B15' THEN s.B15
 WHEN 'B16' THEN s.B16
 WHEN 'B17' THEN s.B17
 WHEN 'B19' THEN s.B19
 WHEN 'B20' THEN s.B20
 WHEN 'B21' THEN s.B21
 WHEN 'B22' THEN s.B22
 WHEN 'B23' THEN s.B23
 WHEN 'B24' THEN s.B24
 WHEN 'B25' THEN s.B25
 WHEN 'B26' THEN s.B26
 WHEN 'B27' THEN s.B27
 WHEN 'B28' THEN s.B28
 WHEN 'B29' THEN s.B29
 WHEN 'B30' THEN s.B30
 WHEN 'B31' THEN s.B31
 WHEN 'B32' THEN s.B32
 WHEN 'B33' THEN s.B33
 WHEN 'B34' THEN s.B34
 WHEN 'B35' THEN s.B35
 WHEN 'B36' THEN s.B36
 WHEN 'B37' THEN s.B37
 WHEN 'B38' THEN s.B38
 END AS value
 FROM beta_wide s JOIN beta_ids i ON 1=1;

CREATE VIEW IF NOT EXISTS well_tag AS
 SELECT w.well,t.*,d.name AS device_name
 FROM (SELECT DISTINCT well FROM device WHERE well IS NOT NULL) w
 JOIN device d ON d.well=w.well OR d.device_type='TST'
      OR d.device_id=CASE WHEN w.well<=8 THEN 30001 WHEN w.well<=17 THEN 30002 ELSE 30003 END
 JOIN tag t ON t.device_id=d.device_id;
CREATE INDEX IF NOT EXISTS ix_late_tag_time ON raw_reading(tag_id,event_ts,arrival_ts) WHERE arrival_ts>event_ts;

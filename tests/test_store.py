"""Hand-checked synthetic tables for all 18 questions and shared checks for each Store."""
from contextlib import closing
import os
import sqlite3

import pytest

from db.load import connect
from db.store import HERE, QueryError, Store

START = 1_796_083_200_000  # December 1, 2026 UTC
STEP = 900_000
END = START + 8 * STEP
RANGE = dict(start=START, end=END)
TP = dict(well=3, tag="TP", **RANGE)


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    path = tmp_path_factory.mktemp("questions") / "tiny.db"
    with closing(connect(path)) as db:
        db.executescript("""
            INSERT INTO device VALUES (20003, 'POC', 'Well 3', 3, NULL), (20004, 'POC', 'Well 4', 4, NULL);
            INSERT INTO tag (tag_id,device_id,field_id,short_name,title,unit,kind) VALUES
                (1,20003,'F7','TP','Tubing','psi','num'),
                (2,20003,'F8','CP','Casing','psi','num'),
                (3,20004,'F7','TP','Tubing','psi','num');
        """)
        streams = {1: [100, 90, 94, 96, None, None, 84, 80],
                   2: [10, 11, None, 12, 12, 12, 12, 12],
                   3: [40, 39, 38, 37, 36, 35, 34, 33]}
        for tag, readings in streams.items():
            for i, value in enumerate(readings):
                stamp = START + i * STEP
                delay = {(2, 1): STEP + 1, (2, 7): 2 * STEP}.get((tag, i), 0)
                p = dict(tag=tag, ts=stamp, arrival=stamp+delay, value=value, end=stamp+STEP,
                         bar=f"{tag}:{i}", count=int(value is not None), missing=int(value is None))
                if value is not None:
                    db.execute("""INSERT INTO raw_reading(tag_id,event_ts,arrival_ts,value_num)
                                  VALUES (:tag,:ts,:arrival,:value)""", p)
                db.execute("""INSERT INTO event_bar
                              (tag_id,bar_type,close_ts,bar_id,open_ts,open,high,low,close,mean,reading_count,missing_count)
                              VALUES (:tag,'TIME_15M',:end,:bar,:ts,:value,:value,:value,:value,:value,:count,:missing)""", p)
                # Assign results directly. This fixture checks retrieval without invoking a formula.
                p.update(band=None if value is None else tag + i / 10,
                         rarity={1: 700, 2: 1000, 3: 900}[tag] if i == 7 else 1,
                         frozen=int(tag == 2 and i == 7), attention=int(tag == 1 and i == 7),
                         status="FROZEN" if tag == 2 and i == 7 else "BRIEF_GAP" if value is None else "LIVE",
                         size={(1, 1): -5, (1, 7): -4}.get((tag, i)))
                db.execute("""INSERT INTO signal_state
                              (tag_id,bar_type,model_ver,close_ts,bar_id,resistance_band,band_rarity,
                               is_frozen,needs_attention,signal_status,move_size)
                              VALUES (:tag,'TIME_15M','beta-1',:end,:bar,:band,:rarity,:frozen,:attention,:status,:size)""", p)
        db.execute("""INSERT INTO beta_wide(tag_id,bar_type,model_ver,close_ts,B12)
                      VALUES (1,'TIME_15M','beta-1',:end,0.35)""", RANGE)
        db.execute("""INSERT INTO alarm_event(event_id,tag_id,rule_name,state,opened_ts,closed_ts,reason)
                      VALUES ('1',1,'Band','OPEN',:at,NULL,'Rare'),('2',2,'Band','CLOSED',:at,:end,'Gone')""",
                   {"at": START + STEP, "end": END})
        db.execute("""INSERT INTO table_stats(name,row_count,newest_ts,bytes)
                      VALUES ('raw_reading',21,:last,4096)""", {"last": END - STEP})
        db.commit()
    return path


@pytest.fixture(scope="module")
def query(tiny):
    return Store(tiny).query


def test_latest_ignores_a_late_arrival(query):
    got = query("Q01", dict(well=3, at=END))
    assert [(r["tag"], r["age_ms"]) for r in got] == [("CP", 2 * STEP), ("TP", STEP)]


def test_readings_are_end_exclusive(query):
    got = query("Q02", TP | {"end": START + 2 * STEP})
    assert [r["value_num"] for r in got] == [100, 90]


def test_results_include_nulls_and_additional_formulas(query):
    got = query("Q03", TP | {"formula": "B04"})
    assert [r["result"] for r in got] == [1, 1.1, 1.2, 1.3, None, None, 1.6, 1.7]
    assert [r["reading"] for r in got] == [100, 90, 94, 96, None, None, 84, 80]
    extra = query("Q03", TP | {"formula": "B12"})
    assert [r["result"] for r in extra] == [None] * 7 + [0.35]


def test_attention_excludes_frozen_and_orders_rarest_first(query):
    assert [r["well"] for r in query("Q04", {"rarity": 500})] == [4, 3]


def test_attention_requires_completed_timer(query):
    assert [r["well"] for r in query("Q05")] == [3]


def test_alignment_respects_both_age_and_arrival(query):
    got = query("Q06", TP | {"other": "CP", "max_age_ms": STEP})
    assert [r["other_value"] for r in got] == [10, 10, None, 12, 12, 12]
    assert [r["age_ms"] for r in got] == [0, STEP, None, 0, 0, STEP]


def test_gaps_include_edges(query):
    got = query("Q07", TP | {"start": START - STEP, "end": END + STEP})
    assert [r["missing_count"] for r in got] == [2, 1, 1]
    assert got[0]["gap_start"] == START + 4 * STEP


def test_frozen_tag(query):
    assert [(r["tag"], r["reading"]) for r in query("Q08")] == [("CP", 12)]


def test_daily_share_counts_missing_slots(query):
    got = query("Q09", RANGE | {"well": 3})
    assert [(r["tag"], r["share"]) for r in got] == [("CP", 7 / 8), ("TP", 6 / 8)]


def test_recovery_includes_unfinished_move(query):
    got = query("Q10", TP | {"sizes": 4})
    assert [(r["move_size"], r["minutes_to_half"]) for r in got] == [(-5, 30), (-4, None)]


def test_monthly_counts_and_completed_mean(query):
    assert query("Q11", TP | {"sizes": 4}) == [
        dict(move_month="2026-12", moves=2, recovered=1, mean_minutes_to_half=30)]


def test_baseline_period_has_the_same_length(query):
    assert query("Q12", TP | {"start": START + 4 * STEP}) == [
        dict(recent_mean=82, earlier_mean=95, change=-13, recent_count=2, earlier_count=4)]


def test_cross_well_uses_same_close(query):
    got = query("Q13", dict(tag="TP", formula="B04", at=END))
    assert [(r["well"], r["result"]) for r in got] == [(3, 1.7), (4, 3.7)]


def test_alarm_duration_excludes_closed_at_that_instant(query):
    assert [r["open_ms"] for r in query("Q14", {"at": END})] == [7 * STEP]


def test_hourly_and_daily_summary(query):
    hourly = query("Q15", TP | {"period_ms": 3_600_000})
    assert hourly[0] == dict(period_start=START, low=90, high=100, average=95, readings=4, missing=0)
    daily, = query("Q15", TP | {"period_ms": 86_400_000})
    assert daily == dict(period_start=START, low=80, high=100, average=544 / 6, readings=6, missing=2)


def test_late_readings_ordered_by_delay(query):
    got = query("Q16", RANGE | {"well": 3})
    assert [r["delay_ms"] for r in got] == [2 * STEP, STEP + 1]


def test_rebuild_detects_wrong_values_missing_bars_and_deleted_raw_readings(query, tiny, tmp_path):
    assert query("Q17", RANGE) == []
    damaged = tmp_path / "changed.db"
    with closing(sqlite3.connect(tiny)) as clean, closing(sqlite3.connect(damaged)) as db:
        clean.backup(db)
        db.execute("UPDATE event_bar SET high=101 WHERE tag_id=1 AND open_ts=:ts", {"ts": START})
        db.execute("DELETE FROM event_bar WHERE tag_id=1 AND open_ts=:ts", {"ts": START + 4 * STEP})
        db.execute("DELETE FROM raw_reading WHERE tag_id=2 AND event_ts=:ts", {"ts": START + STEP})
        db.commit()
    got = Store(damaged).query("Q17", RANGE)
    assert [(r["tag_id"], r["open_ts"]) for r in got] == [(1, START), (1, START + 4 * STEP), (2, START + STEP)]


def test_table_snapshot(query):
    assert query("Q18") == [dict(name="raw_reading", row_count=21, newest_ts=END-STEP, bytes=4096)]


def _parquet_fixture(tiny, directory):
    """Use the optional local DuckDB driver with the same hand-checked data."""
    duckdb = pytest.importorskip("duckdb", reason="DuckDB draft needs the optional duckdb package.")
    import pyarrow as pa
    import pyarrow.parquet as pq

    output = directory / "parquet"
    output.mkdir()
    types = {"INTEGER": pa.int64(), "REAL": pa.float64(), "TEXT": pa.string()}
    selects = {
        "device": "SELECT * FROM device", "tag": "SELECT * FROM tag",
        "raw_reading": "SELECT * FROM raw_reading", "event_bar": "SELECT * FROM event_bar",
        "model_params": "SELECT * FROM model_params", "signal_state": "SELECT * FROM signal_state",
        "beta_extra": "SELECT * FROM beta_extra", "checkpoint": "SELECT * FROM checkpoint",
        "alarm_event": "SELECT * FROM alarm_event", "table_stats": "SELECT * FROM table_stats",
    }
    with closing(sqlite3.connect(tiny)) as db:
        db.row_factory = sqlite3.Row
        for name, sql in selects.items():
            fields = db.execute("SELECT name, type FROM pragma_table_info(:name)", {"name": name})
            schema = pa.schema([(k, pa.float64() if name=="beta_extra" and k=="value" else types[t.upper()]) for k, t in fields])
            table = pa.Table.from_pylist([dict(row) for row in db.execute(sql)], schema=schema)
            pq.write_table(table, output / f"{name}.parquet")
    path = directory / "draft.duckdb"
    with closing(duckdb.connect(str(path))) as db:
        db.execute((HERE / "schema_duckdb.sql").read_text(encoding="utf-8"))
    return path


@pytest.mark.parametrize("backend", ["sqlite", "timescale", "oracle", "duckdb"])
def test_store_contract(backend, tiny, tmp_path, monkeypatch):
    setting = f"BETA_TEST_{backend.upper()}"
    path = tiny if backend == "sqlite" else os.getenv(setting)
    local_parquet = backend == "duckdb" and not path
    if local_parquet:
        monkeypatch.chdir(tmp_path)
        path = _parquet_fixture(tiny, tmp_path)
    if not path:
        message = f"{backend} draft has no prepared test database. Set {setting} to opt in."
        print(message)
        pytest.skip(message)
    store = Store(path, backend)
    assert store.draft == (backend != "sqlite")
    assert [spec["name"] for spec in store.catalog()] == [f"Q{i:02d}" for i in range(1, 19)]
    for item in store.catalog():
        params = item["example"]
        if local_parquet:
            params = params | {k: END for k in ("at", "end") if k in params}
            if "start" in params:
                params["start"] = START
        result = store.query(item["name"], params)
        assert isinstance(result, list) and all(isinstance(row, dict) for row in result)
        if local_parquet:
            assert result == Store(tiny).query(item["name"], params)


@pytest.mark.parametrize("name, params", [
    ("SELECT 1", {}), ("Q02", {}), ("Q02", TP | {"tag": "' OR TRUE"}),
    ("Q02", TP | {"sql": "SELECT 1"}), ("Q02", TP | {"well": True}),
    ("Q02", TP | {"well": 25}), ("Q02", TP | {"tag": "UNKNOWN"}),
    ("Q03", TP | {"formula": "B99"}), ("Q04", {"rarity": float("nan")}),
    ("Q17", RANGE | {"start": START + 1}), ("Q17", RANGE | {"end": START}),
])
def test_invalid_questions_and_parameters(query, name, params):
    with pytest.raises(QueryError):
        query(name, params)


def test_limits_and_read_only_database(tiny, query):
    with pytest.raises(QueryError, match="More than"):
        query("Q02", TP, limit=2)
    with pytest.raises(QueryError, match="Time limit"):
        query("Q17", RANGE, timeout=1e-10)
    with closing(Store(tiny)._connect(1)) as db, pytest.raises(sqlite3.OperationalError, match="readonly"):
        db.execute("DELETE FROM device")
    changed = Store.catalog()
    changed[0]["sql"] = "SELECT 1"
    assert Store.catalog()[0]["sql"] != changed[0]["sql"]

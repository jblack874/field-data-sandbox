"""Unit and integration tests for connector/ using a fake HTTP session and fake Oracle connection."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import random
from typing import Any

import numpy as np
import pandas as pd
import pytest

from connector.__main__ import main
from connector.client import ZdScadaClient
from connector.clocks import estimate_clock_offset
from connector.config import ApiSettings, redact_text, validate_base_url
from connector.oracle_loader import load_store_to_oracle, normalize_reading_value
from connector.pull import compute_chunk_windows, pull
from connector.quality import write_quality_report
from connector.store import load_frames, rows_to_device_frames, write_devices_parquet
from connector.topology import build_device_meta


@dataclass
class FakeResponse:
    status_code: int
    payload: dict[str, Any] | None = None
    text: str = ""
    headers: dict[str, str] | None = None

    def __post_init__(self) -> None:
        if self.headers is None:
            self.headers = {}
        if not self.text and self.payload is not None:
            import json

            self.text = json.dumps(self.payload)

    def json(self) -> dict[str, Any]:
        if self.payload is None:
            raise ValueError("No JSON payload")
        return self.payload


class FakeSession:
    def __init__(self, handler: Any) -> None:
        self.handler = handler
        self.calls: list[dict[str, Any]] = []

    def request(
        self,
        method: str,
        url: str,
        timeout: float = 60.0,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> FakeResponse:
        call = {
            "method": method,
            "url": url,
            "timeout": timeout,
            "params": params or {},
            "json": json,
            "headers": headers or {},
        }
        self.calls.append(call)
        return self.handler(call)


def _sample_devices() -> list[dict[str, Any]]:
    return [
        {"id": "10001", "name": "MTR-1", "type": "Sales Meter"},
        {"id": "20001", "name": "POC-1", "type": "Rodlift Controller"},
        {"id": "30001", "name": "CMP-1", "type": "Compressor"},
    ]


def test_url_validation_and_redaction() -> None:
    assert validate_base_url("https://scada.example.com/api/") == "https://scada.example.com/api"
    assert validate_base_url("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    assert validate_base_url("http://localhost:8000") == "http://localhost:8000"
    assert validate_base_url("http://[::1]:8000") == "http://[::1]:8000"

    with pytest.raises(ValueError):
        validate_base_url("http://127.0.0.1.example.com:8000")
    with pytest.raises(ValueError):
        validate_base_url("http://example.com:8000")

    settings = ApiSettings(
        base_url="http://127.0.0.1:8000",
        username="demo",
        password="s3cr3t/password+1",
        company_id="000",
    )
    assert "s3cr3t/password+1" not in repr(settings)

    raw_err = (
        "POST http://127.0.0.1:8000/zdapi/auth/login?password=s3cr3t%2Fpassword%2B1 "
        "token=tok_xyz failed"
    )
    redacted = redact_text(raw_err, ("s3cr3t/password+1", "tok_xyz"))
    assert "s3cr3t" not in redacted
    assert "tok_xyz" not in redacted
    assert "?password=" not in redacted


def test_retries_401_429_503_and_400_no_retry(tmp_path: Path) -> None:
    sleeps: list[float] = []
    state = {"login_count": 0, "device_calls": 0, "expired_used": False}

    def handler(call: dict[str, Any]) -> FakeResponse:
        url = call["url"]
        if url.endswith("/zdapi/auth/login"):
            state["login_count"] += 1
            tok = "tok_1" if state["login_count"] == 1 else "tok_2"
            return FakeResponse(200, {"token": tok})
        if url.endswith("/zdapi/search/device"):
            state["device_calls"] += 1
            auth = call["headers"].get("Authorization", "")
            if auth == "Bearer tok_1" and not state["expired_used"]:
                state["expired_used"] = True
                return FakeResponse(401, {"error": "expired"})
            if state["device_calls"] == 2:
                return FakeResponse(429, {"error": "rate"}, headers={"Retry-After": "7"})
            if state["device_calls"] == 3:
                return FakeResponse(503, {"error": "busy"})
            return FakeResponse(200, {"devices": _sample_devices()})
        if url.endswith("/zdapi/log/logQuery"):
            return FakeResponse(200, {"rows": [], "warnings": ["w1"]})
        return FakeResponse(400, {"error": "bad"})

    settings = ApiSettings(
        base_url="http://127.0.0.1:8000",
        username="demo",
        password="secret_password",
        company_id="000",
        backoff_base_sec=0.01,
    )
    client = ZdScadaClient(settings, session=FakeSession(handler), sleeper=sleeps.append, rng=random.Random(0))
    summary = pull(client, "sv", "2026-06-01 00:00:00", "2026-06-02 00:00:00", tmp_path)

    assert state["login_count"] == 2
    assert 7.0 in sleeps
    assert summary["warnings"] == ["w1"] * 3  # one reply for each device type

    # 400 is not retried.
    query_calls = {"n": 0}

    def bad_handler(call: dict[str, Any]) -> FakeResponse:
        if call["url"].endswith("/zdapi/auth/login"):
            return FakeResponse(200, {"token": "tok_ok"})
        if call["url"].endswith("/zdapi/search/device"):
            return FakeResponse(200, {"devices": _sample_devices()})
        query_calls["n"] += 1
        return FakeResponse(400, {"error": "invalid secret_password tok_ok"})

    bad_client = ZdScadaClient(settings, session=FakeSession(bad_handler), sleeper=sleeps.append)
    with pytest.raises(Exception) as exc_info:
        pull(bad_client, "sv", "2026-06-01 00:00:00", "2026-06-02 00:00:00", tmp_path / "bad")
    msg = str(exc_info.value)
    assert "secret_password" not in msg
    assert "tok_ok" not in msg
    assert query_calls["n"] == 1


def test_split_on_413_and_chunk_boundary_rows(tmp_path: Path) -> None:
    def handler(call: dict[str, Any]) -> FakeResponse:
        url = call["url"]
        if url.endswith("/zdapi/auth/login"):
            return FakeResponse(200, {"token": "tok"})
        if url.endswith("/zdapi/search/device"):
            return FakeResponse(200, {"devices": [{"id": "10001", "name": "MTR-1", "type": "Sales Meter"}]})
        body = call["json"]
        dev_filter = body["deviceSelection"]["deviceTypesFilter"]
        if dev_filter != ["MTR"]:
            return FakeResponse(200, {"rows": []})
        start = body["window"]["startDate"]
        end = body["window"]["endDate"]
        # Split full 1-day window with 413.
        if start == "2026-06-01 00:00:00" and end == "2026-06-02 00:00:00":
            return FakeResponse(413, {"error": "too large"})
        rows = [
            {"deviceId": 10001, "dateTime": start, "fields": {"sv/F1": "10.0"}},
            {"deviceId": 10001, "dateTime": end, "fields": {"sv/F1": "20.0"}},
        ]
        return FakeResponse(200, {"rows": rows})

    settings = ApiSettings(base_url="http://127.0.0.1:8000", username="demo", password="pw", company_id="000")
    client = ZdScadaClient(settings, session=FakeSession(handler), sleeper=lambda _: None)
    summary = pull(client, "sv", "2026-06-01 00:00:00", "2026-06-02 00:00:00", tmp_path, chunk_days=1)
    assert summary["rows_received"] == 4

    frames = load_frames("sv", [10001], "2026-06-01 00:00:00", "2026-06-03 00:00:00", tmp_path)
    df = frames[10001]
    assert list(df["time"]) == [
        pd.Timestamp("2026-06-01 00:00:00"),
        pd.Timestamp("2026-06-01 12:00:00"),
        pd.Timestamp("2026-06-02 00:00:00"),
    ]
    assert len(df) == 3


def test_idempotent_pull_resume_force_and_merge_precedence(tmp_path: Path) -> None:
    call_phase = {"force_missing": False}

    def handler(call: dict[str, Any]) -> FakeResponse:
        url = call["url"]
        if url.endswith("/zdapi/auth/login"):
            return FakeResponse(200, {"token": "tok"})
        if url.endswith("/zdapi/search/device"):
            return FakeResponse(200, {"devices": [{"id": "10001", "name": "MTR-1", "type": "Sales Meter"}]})
        body = call["json"]
        if body["deviceSelection"]["deviceTypesFilter"] != ["MTR"]:
            return FakeResponse(200, {"rows": []})
        start = body["window"]["startDate"]
        if call_phase["force_missing"]:
            rows = [
                {"deviceId": 10001, "dateTime": start, "fields": {"sv/F1": None, "sv/F2": "99.0"}},
            ]
        else:
            rows = [
                {"deviceId": 10001, "dateTime": start, "fields": {"sv/F1": "12.5", "sv/F2": None}},
            ]
        return FakeResponse(200, {"rows": rows})

    settings = ApiSettings(base_url="http://127.0.0.1:8000", username="demo", password="pw", company_id="000")
    session = FakeSession(handler)
    client = ZdScadaClient(settings, session=session, sleeper=lambda _: None)

    s1 = pull(client, "sv", "2026-06-01 00:00:00", "2026-06-03 00:00:00", tmp_path, chunk_days=1)
    assert s1["chunks_done"] == 2
    assert s1["rows_added"] == 2

    # Second run adds no rows and skips chunks.
    s2 = pull(client, "sv", "2026-06-01 00:00:00", "2026-06-03 00:00:00", tmp_path, chunk_days=1)
    assert s2["chunks_skipped"] == 2
    assert s2["rows_added"] == 0

    # Resume with an extra day only pulls the new chunk.
    s3 = pull(client, "sv", "2026-06-01 00:00:00", "2026-06-04 00:00:00", tmp_path, chunk_days=1)
    assert s3["chunks_skipped"] == 2
    assert s3["chunks_done"] == 1

    # --force pulls again; missing F1 must not erase 12.5, new F2 99.0 wins.
    call_phase["force_missing"] = True
    s4 = pull(client, "sv", "2026-06-01 00:00:00", "2026-06-03 00:00:00", tmp_path, force=True, chunk_days=1)
    assert s4["chunks_done"] == 2
    df = load_frames("sv", [10001], "2026-06-01 00:00:00", "2026-06-02 00:00:00", tmp_path)[10001]
    assert df.loc[0, "F1"] == pytest.approx(12.5)
    assert df.loc[0, "F2"] == pytest.approx(99.0)


def test_unparsed_null_and_zero_handling(tmp_path: Path) -> None:
    rows = [
        {
            "deviceId": 10001,
            "dateTime": "2026-06-01 00:00:00",
            "fields": {"sv/F1": "0", "sv/F2": None, "sv/F3": "bad_num", "sv/S1": "FLOWING", "sv/B1": "false"},
        },
        {
            "deviceId": 10001,
            "dateTime": "2026-06-01 00:15:00",
            "fields": {"sv/F1": "nan", "sv/F2": "inf", "sv/F3": "5.0", "sv/S1": None, "sv/B1": "true"},
        },
    ]
    frames, unparsed = rows_to_device_frames(rows, "MTR", "sv")
    df = frames[10001]
    assert df.loc[0, "F1"] == 0.0
    assert np.isnan(df.loc[0, "F2"])
    assert np.isnan(df.loc[0, "F3"])
    assert df["B1"].tolist() == [False, True]
    assert np.isnan(df.loc[1, "F1"])
    assert len(unparsed) == 3


def _wave_channels(offset: int, columns: dict[str, float]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Ten days of 15-minute readings, and hourly averages stamped by a clock that is ahead by offset minutes."""
    rng = np.random.default_rng(3)
    times = pd.date_range("2026-06-01", periods=960, freq="15min")
    spot = pd.DataFrame({"time": times})
    for name, size in columns.items():
        spot[name] = size * (10 + np.sin(np.arange(960) * 2 * np.pi / 96) + rng.normal(0, 0.3, 960))
    stamped = spot.assign(time=times + pd.Timedelta(minutes=offset)).set_index("time")
    return spot, stamped.resample("h").mean().reset_index()


@pytest.mark.parametrize("offset", [-60, 0, 60])
def test_clock_offset_is_found(offset: int) -> None:
    found, confidence = estimate_clock_offset(*_wave_channels(offset, {"F1": 1.0}), ["F1"])
    assert found == offset and confidence > 0.5


def test_clock_offset_flat_short_or_mixed_scale() -> None:
    spot, hourly = _wave_channels(60, {"F1": 1.0, "F3": 20000.0})
    assert estimate_clock_offset(spot, hourly.assign(F3=hourly["F3"].sample(frac=1, random_state=1).values), ["F1"])[0] == 60
    flat = [d.assign(F1=42.0) for d in (spot, hourly)]
    assert estimate_clock_offset(*flat, ["F1"]) == (None, 0.0)
    assert estimate_clock_offset(spot, hourly.head(40), ["F1"]) == (None, 0.0)
    assert estimate_clock_offset(*_wave_channels(-7, {"F1": 1.0}), ["F1"])[0] in range(-15, 0)


def test_quality_report_hand_worked_case(tmp_path: Path) -> None:
    dev_dir = tmp_path / "sv"
    dev_dir.mkdir(parents=True)
    df = pd.DataFrame(
        {
            "time": pd.to_datetime(
                [
                    "2026-06-01 00:00:00",
                    "2026-06-01 00:15:00",
                    "2026-06-01 01:00:00",
                    "2026-06-01 01:15:00",
                ]
            ),
            "F1": [10.0, 10.0, np.nan, 20.0],
            "F2": [1.0, 2.0, 3.0, 4.0],
            "F3": [1.0, 2.0, 3.0, 4.0],
            "F4": [1.0, 2.0, 3.0, 4.0],
            "F5": [1.0, 2.0, 3.0, 4.0],
            "F6": [1.0, 2.0, 3.0, 4.0],
            "S1": ["FLOWING", "FLOWING", "FLOWING", "SHUT_IN"],
            "B1": [False, False, True, True],
        }
    )
    df.to_parquet(dev_dir / "10001.parquet", index=False)

    out_path = write_quality_report("sv", tmp_path)
    qdf = pd.read_csv(out_path)
    f1_row = qdf[(qdf["deviceId"] == 10001) & (qdf["field"] == "F1")].iloc[0]
    assert int(f1_row["rows"]) == 4
    assert float(f1_row["percentMissing"]) == pytest.approx(25.0)
    assert float(f1_row["longestGapMinutes"]) == pytest.approx(60.0)
    assert int(f1_row["longestUnchangedRun"]) == 2
    assert float(f1_row["min"]) == pytest.approx(10.0)
    assert float(f1_row["max"]) == pytest.approx(20.0)

    s1_row = qdf[(qdf["deviceId"] == 10001) & (qdf["field"] == "S1")].iloc[0]
    assert pd.isna(s1_row["min"])
    assert pd.isna(s1_row["max"])


class FakeCursor:
    def __init__(self, conn: "FakeConnection") -> None:
        self.conn = conn

    def executemany(self, sql: str, rows: Any) -> None:
        sql_upper = " ".join(sql.split()).upper()
        if "MERGE INTO SCADA_DEVICE" in sql_upper:
            self.conn.events.append("MERGE_DEVICE")
        elif "MERGE INTO SCADA_TAG" in sql_upper:
            self.conn.events.append("MERGE_TAG")
        elif "INSERT INTO STG_SCADA_READING" in sql_upper:
            self.conn.events.append("INSERT_STG")
            if self.conn.fail_on_insert:
                raise RuntimeError("simulated insert failure")

    def execute(self, sql: str, params: Any = None) -> None:
        sql_upper = " ".join(sql.split()).upper()
        if "MERGE INTO SCADA_READING" in sql_upper:
            self.conn.events.append("MERGE_READING")


class FakeConnection:
    def __init__(self, fail_on_insert: bool = False) -> None:
        self.events: list[str] = []
        self.fail_on_insert = fail_on_insert

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def commit(self) -> None:
        self.events.append("COMMIT")

    def rollback(self) -> None:
        self.events.append("ROLLBACK")

    def close(self) -> None:
        self.events.append("CLOSE")


def test_oracle_loader_order_and_rollback(tmp_path: Path) -> None:
    assert normalize_reading_value(0.0) == (0.0, None)
    assert normalize_reading_value(True) == (None, "true")
    assert normalize_reading_value(np.nan) == (None, None)

    sv_dir = tmp_path / "sv"
    sv_dir.mkdir(parents=True)
    df = pd.DataFrame(
        {
            "time": pd.to_datetime(["2026-06-01 00:00:00"]),
            "F1": [12.5],
            "F2": [1.0],
            "F3": [1.0],
            "F4": [1.0],
            "F5": [1.0],
            "F6": [1.0],
            "S1": ["FLOWING"],
            "B1": [False],
        }
    )
    df.to_parquet(sv_dir / "10001.parquet", index=False)
    write_devices_parquet([build_device_meta({"id": "10001", "name": "M"})], tmp_path)

    ok_conn = FakeConnection(fail_on_insert=False)
    sent = load_store_to_oracle("sv", tmp_path, ok_conn, batch_size=5000)
    assert sent > 0
    assert ok_conn.events[:3] == ["MERGE_DEVICE", "MERGE_TAG", "COMMIT"]
    assert ok_conn.events[3:6] == ["INSERT_STG", "MERGE_READING", "COMMIT"]

    bad_conn = FakeConnection(fail_on_insert=True)
    with pytest.raises(RuntimeError):
        load_store_to_oracle("sv", tmp_path, bad_conn, batch_size=5000)
    assert "ROLLBACK" in bad_conn.events


def test_oracle_batches_keep_nulls_and_need_a_store(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Run pull first"):
        load_store_to_oracle("sv", tmp_path, FakeConnection())
    frames, _ = rows_to_device_frames(
        [{"deviceId": 10001, "dateTime": "2026-06-01 00:00:00", "fields": {"sv/F1": "1", "sv/S1": "FLOWING"}}], "MTR", "sv")
    (tmp_path / "sv").mkdir()
    frames[10001].to_parquet(tmp_path / "sv/10001.parquet", index=False)
    write_devices_parquet([build_device_meta({"id": "10001", "name": "M"})], tmp_path)
    conn = FakeConnection()
    assert load_store_to_oracle("sv", tmp_path, conn, batch_size=3) == 8  # one row, eight fields, six of them null
    assert conn.events[3:] == ["INSERT_STG", "MERGE_READING", "COMMIT"] * 3
    assert normalize_reading_value("101") == (None, "101")


def test_chunks_line_up_before_the_anchor() -> None:
    windows = compute_chunk_windows("2026-05-20 00:00:00", "2026-06-03 00:00:00")
    assert [str(a)[:10] for a, _ in windows] == ["2026-05-20", "2026-05-25", "2026-06-01"]


def _day_server(call: dict[str, Any]) -> FakeResponse:
    """A small server with one meter and a reading at the start of every hour."""
    if call["url"].endswith("/login"):
        return FakeResponse(200, {"token": "tok"})
    if call["url"].endswith("/device"):
        return FakeResponse(200, {"devices": _sample_devices()[:1]})
    window = call["json"]["window"]
    times = pd.date_range(window["startDate"], window["endDate"], freq="h", inclusive="left")
    return FakeResponse(200, {"rows": [
        {"deviceId": 10001, "dateTime": str(t), "fields": {"sv/F1": str(t.hour)}} for t in times]})


def test_crash_then_resume_matches_a_clean_pull(tmp_path: Path) -> None:
    settings = ApiSettings("http://127.0.0.1:8000", "demo", "pw", "000", max_retries=0)
    queries = {"n": 0}

    def crashing(call: dict[str, Any]) -> FakeResponse:
        if call["url"].endswith("/logQuery"):
            queries["n"] += 1
            if queries["n"] == 3:
                raise KeyboardInterrupt
        return _day_server(call)

    window = ("sv", "2026-06-01 00:00:00", "2026-06-06 00:00:00")
    with pytest.raises(KeyboardInterrupt):
        pull(ZdScadaClient(settings, session=FakeSession(crashing)), *window, tmp_path / "a", chunk_days=1)
    client = ZdScadaClient(settings, session=FakeSession(_day_server))
    resumed = pull(client, *window, tmp_path / "a", chunk_days=1)
    assert (resumed["chunks_skipped"], resumed["chunks_done"]) == (2, 3)
    pull(client, *window, tmp_path / "b", chunk_days=1)
    one, two = (load_frames("sv", None, None, None, tmp_path / x)[10001] for x in "ab")
    pd.testing.assert_frame_equal(one, two)
    assert len(one) == 120


def test_empty_chunk_is_asked_for_again(tmp_path: Path) -> None:
    settings = ApiSettings("http://127.0.0.1:8000", "demo", "pw", "000")
    window = ("sv", "2026-06-01 00:00:00", "2026-06-02 00:00:00", tmp_path)

    def no_data_yet(call: dict[str, Any]) -> FakeResponse:
        return FakeResponse(200, {"rows": []}) if call["url"].endswith("/logQuery") else _day_server(call)

    assert pull(ZdScadaClient(settings, session=FakeSession(no_data_yet)), *window)["rows_added"] == 0
    assert pull(ZdScadaClient(settings, session=FakeSession(_day_server)), *window)["rows_added"] == 24


def test_commands_report_errors_without_secrets(tmp_path: Path, monkeypatch: Any, capsys: Any) -> None:
    monkeypatch.setenv("API_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("API_PASS", "hunter2")
    monkeypatch.setattr("connector.client.time.sleep", lambda _: None)
    where = ["--store-dir", str(tmp_path)]
    assert main(["quality", "--channel", "sv", *where]) == 1
    monkeypatch.setattr("connector.__main__.ZdScadaClient", lambda s: ZdScadaClient(s, session=FakeSession(
        lambda call: FakeResponse(401, text="no user for password hunter2")), sleeper=lambda _: None))
    assert main(["pull", "--channel", "sv", "--start", "2026-06-01 00:00:00", "--end", "2026-06-02 00:00:00", *where]) == 1
    err = capsys.readouterr().err
    assert "Run pull first" in err and "Login failed" in err
    assert "hunter2" not in err and "Traceback" not in err

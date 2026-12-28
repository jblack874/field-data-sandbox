"""API tests on small hand-made data. They never touch the real data/ or results/ folders."""
import io
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import app as server

WHO = {"companyId": "000"}
SECRET = "do-not-serve"


@pytest.fixture
def api(tmp_path, monkeypatch):
    for name in ("data", "results", "answer_key"):
        (tmp_path / name).mkdir()
    # 48 hourly rows, F1 = 0..47, on a meter whose RTU clock is 60 minutes ahead.
    times = pd.date_range("2026-06-01", periods=48, freq="h")
    pd.DataFrame({"dateTime": times.strftime(server.FMT), "F1": range(48), "F2": [""] + [100.5] * 47,
                  "S1": "FLOWING", "B1": "false"}).to_csv(tmp_path / "data/10001.csv", index=False)
    (tmp_path / "answer_key/key.csv").write_text(SECRET)
    (tmp_path / "results/events_baseline.csv").write_text(
        "eventId,deviceId,kind,type,startTime,endTime,detectedAt,score,fields,reason\n"
        "E1,10001,FAULT,STUCK_VALVE,2026-07-01 00:00:00,2026-07-01 02:00:00,2026-07-01 01:00:00,0.6,F1,why\n")
    monkeypatch.setattr(server, "DATA", tmp_path / "data")
    monkeypatch.setattr(server, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(server, "DEVICES", [
        dict(id=10001, name="M", typeCode="MTR", groupId=1, rtuOffsetMin=60),
        dict(id=20001, name="P", typeCode="POC", groupId=2, rtuOffsetMin=0)])
    for name, value in dict(CONTRACT_HOUR=9, RATE=0, ERROR_RATE=0, LATENCY_MS=0, MAX_ROWS=500000).items():
        monkeypatch.setattr(server, name, value)
    server.load.cache_clear()
    server.hits.clear()
    client = TestClient(server.app)
    tok = client.post("/zdapi/auth/login", params={**WHO, "username": server.USER, "password": server.PASS})
    client.headers["Authorization"] = "Bearer " + tok.json()["token"]
    return client


def query(api, fields=("sv/F1",), select=None, window=None, export="JSON", path="logQuery", **options):
    body = {"deviceSelection": select or {"deviceIds": [10001]},
            "window": window or {"startDate": "2026-05-30 00:00:00", "endDate": "2026-06-10 00:00:00"},
            "fields": [{"path": f, "title": f} for f in fields], "options": options}
    return api.post("/zdapi/log/" + path, params={**WHO, "exportType": export}, json=body)


def values(reply, field="sv/F1"):
    return {r["dateTime"]: r["fields"][field] for r in reply.json()["rows"]}


def test_login_and_token_errors(api):
    login = lambda **k: api.post("/zdapi/auth/login", params={
        **WHO, "username": server.USER, "password": server.PASS, **k}).status_code
    assert login() == 200 and login(password="x") == 401 and login(companyId="9") == 401
    assert api.get("/zdapi/search/device", params={"companyId": "9"}).status_code == 403
    for token in server.tokens:
        server.tokens[token] = 0
    assert api.get("/zdapi/search/device", params=WHO).status_code == 401


def test_device_selection(api):
    count = lambda s: len(query(api, select=s).json()["rows"])
    assert count({"all": True}) == count({"groupIds": [1]}) == count({"deviceIds": [10001]}) == 48
    assert query(api, select={"all": True, "groupIds": [1]}).status_code == 400
    assert query(api, select={"all": False}).status_code == 400


def test_window_and_latest(api):
    got = values(query(api, window={"startDate": "2026-06-01 01:00:00", "endDate": "2026-06-01 03:00:00"}))
    assert got == {"2026-06-01 01:00:00": "1", "2026-06-01 02:00:00": "2"}
    assert values(query(api, window={"latestValues": True})) == {"2026-06-02 23:00:00": "47"}
    assert len(query(api, path="logquery").json()["rows"]) == 48


def test_daily_channel_uses_contract_day_on_rtu_clock(api, monkeypatch):
    # RTU is 1 h ahead, so 09:00 RTU is reading 8. First bucket is 0..7, next is 8..31.
    got = values(query(api, ["daily/F1"]), "daily/F1")
    assert got["2026-05-31 09:00:00"] == "3.5" and got["2026-06-01 09:00:00"] == "19.5"
    monkeypatch.setattr(server, "CONTRACT_HOUR", 0)
    got = values(query(api, ["daily/F1"]), "daily/F1")
    assert got["2026-06-01 00:00:00"] == "11"  # RTU midnight to midnight is readings 0..22


def test_normalize_stays_on_calendar_and_hourly_is_shifted(api):
    assert values(query(api, normalize="DAILY")) == {"2026-06-01 00:00:00": "11.5", "2026-06-02 00:00:00": "35.5"}
    assert len(values(query(api, normalize="HOURLY"))) == 48
    assert values(query(api, ["hourly/F1"]), "hourly/F1")["2026-06-01 01:00:00"] == "0"


def test_types_and_formats_agree(api):
    fields = ["sv/F1", "sv/F2", "sv/S1", "sv/B1"]
    rows = query(api, fields).json()["rows"]
    assert rows[0]["fields"] == {"sv/F1": "0", "sv/F2": None, "sv/S1": "FLOWING", "sv/B1": "false"}
    table = pd.read_csv(io.StringIO(query(api, fields, export="CSV").text), dtype=str)
    parquet = pd.read_parquet(io.BytesIO(query(api, fields, export="PARQUET").content))
    for f in fields:
        want = [r["fields"][f] for r in rows]
        assert [None if pd.isna(v) else v for v in table[f]] == want
        assert [None if pd.isna(v) else v for v in parquet[f]] == want


def test_unknown_field_warns_and_row_cap(api, monkeypatch):
    assert "sv/F99" in " ".join(query(api, ["sv/F1", "sv/F99"]).json()["warnings"])
    monkeypatch.setattr(server, "MAX_ROWS", 47)
    assert query(api).status_code == 413


def test_wide_window_over_little_data_is_allowed(api):
    wide = {"startDate": "2000-01-01 00:00:00", "endDate": "2090-01-01 00:00:00"}
    assert len(query(api, window=wide).json()["rows"]) == 48


def test_slow_reply_does_not_block_other_requests(api, monkeypatch):
    monkeypatch.setattr(server, "LATENCY_MS", 600)
    with api, ThreadPoolExecutor() as pool:
        slow = pool.submit(query, api)
        time.sleep(0.15)
        began = time.time()
        assert api.get("/tags").status_code == 200
        assert time.time() - began < 0.3 and slow.result().status_code == 200


def test_trouble_mode(api, monkeypatch):
    monkeypatch.setattr(server, "ERROR_RATE", 1)
    assert query(api).status_code == 503
    monkeypatch.setattr(server, "ERROR_RATE", 0)
    monkeypatch.setattr(server, "RATE", 1)
    assert query(api).status_code == 200
    limited = query(api)
    assert limited.status_code == 429 and 1 <= int(limited.headers["Retry-After"]) <= 61


def test_sandbox_routes(api):
    assert api.get("/sandbox/runs", params=WHO).json() == {"runs": ["baseline"]}
    event = api.get("/sandbox/events", params={**WHO, "run": "baseline"}).json()["events"][0]
    assert (event["eventId"], event["deviceId"], event["score"]) == ("E1", 10001, 0.6)
    for run in ("nope", "../answer_key/key", "..\\answer_key\\key", ""):
        assert api.get("/sandbox/events", params={**WHO, "run": run}).status_code in (400, 404)
    assert api.get("/sandbox/runs", params=WHO, headers={"Authorization": ""}).status_code == 401


def test_no_runs_means_an_empty_list(api):
    (server.RESULTS / "events_baseline.csv").unlink()
    assert api.get("/sandbox/runs", params=WHO).json() == {"runs": []}


def test_answer_key_is_never_served_and_login_is_not_logged(api, capsys):
    for path in ("/answer_key/key.csv", "/static/../answer_key/key.csv", "/data/10001.csv", "/tags", "/"):
        assert SECRET not in api.get(path).text
    api.post("/zdapi/auth/login", params={**WHO, "username": "u", "password": "hunter2"})
    out = capsys.readouterr().out
    assert "/zdapi/auth/login 401" in out and "hunter2" not in out

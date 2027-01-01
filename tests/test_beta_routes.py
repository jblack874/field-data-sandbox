"""Signed Beta requests against a small temporary field, with no network or real-time waits."""
from contextlib import closing
from copy import copy
import json

from fastapi.testclient import TestClient
import pandas as pd
import pytest

import app
from db.load import connect, load
from live import web

STEP = 900_000
START = 1_796_083_200_000
COUNT = 56
END = START + STEP * COUNT
FORMULA = {"name": "My pressure", "formula": "abs(X - 200)", "unit": "psi",
           "description": "Distance from 200", "tip": {"high": "Far from 200"}}
APPLY = {"well": 3, "stream": "TP", "params": {}}
READINGS = {"well": 3, "tags": "TP,BT_LOST,BT_STATUS"}
PREFIX = "/sandbox/"
ROUTES = [
    ("GET", "functions"), ("GET", "workbench"), ("GET", "formulas"), ("POST", "formulas"),
    ("PUT", "formulas/my-1"), ("DELETE", "formulas/my-1"), ("POST", "formulas/B04/apply"),
    ("GET", "testbench"), ("GET", "series"), ("GET", "stream"), ("GET", "health"),
    ("GET", "queries"), ("POST", "queries/Q01"), ("GET", "attention"),
]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    folder = tmp_path_factory.mktemp("beta-api")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(app, "DATA", folder)
        mp.setattr(app, "USERDATA", folder)
        mp.setattr(app, "tokens", {})
        mp.setattr(app, "hits", {})
        app.load.cache_clear()
        values = [200 + (i % 7) for i in range(COUNT)]
        values[-1] = None
        pd.DataFrame({"dateTime": pd.date_range("2026-12-01", periods=COUNT, freq="15min"),
                      "F7": values, "F8": list(range(COUNT))}).to_csv(folder / "20003.csv", index=False)
        with closing(connect(folder / "beta.db")) as db:
            field = copy(app.field)
            field.devices = {n: app.field.devices[n] for n in (20003, 90001)}
            load(db, field, {"TP", "CP", "BT_LOST"})
            db.execute("""UPDATE signal_state SET band_rarity=650, needs_attention=1,
                          signal_status='LIVE', is_frozen=0
                          WHERE close_ts=:end AND tag_id IN (SELECT tag_id FROM tag WHERE short_name='CP')""",
                       {"end": END})
            db.commit()
        with TestClient(app.app) as api:
            api.params = {"companyId": app.COMPANY}
            login = api.post("/zdapi/auth/login", params={"username": app.USER, "password": app.PASS})
            api.headers["Authorization"] = "Bearer " + login.json()["token"]
            yield api
        app.load.cache_clear()


@pytest.mark.parametrize("method,path", ROUTES)
def test_every_route_requires_login_and_appears_in_docs(client, method, path):
    response = client.request(method, PREFIX + path, headers={"Authorization": ""})
    assert response.status_code == 401
    key = path.replace("my-1", "{formula_id}").replace("B04", "{formula_id}").replace("Q01", "{name}")
    operation = app.app.openapi()["paths"][PREFIX + key][method.lower()]
    assert operation["security"] and "example" in json.dumps(operation)


@pytest.mark.parametrize("method,path", ROUTES)
def test_unrecognised_query_string_is_rejected(client, method, path):
    response = client.request(method, PREFIX + path, params={"unrecognised": 1})
    assert response.status_code == 422 and "unrecognised" in response.text


def test_metadata_and_series(client):
    functions = client.get(PREFIX + "functions").json()["functions"]
    rsi = next(f for f in functions if f["name"] == "rsi")
    assert rsi["library"] == "Beta" and {"kind", "default"} <= rsi["params"][0].keys()
    bench = client.get(PREFIX + "testbench").json()
    assert bench["device"]["id"] == 90001 and bench["count"] == COUNT
    lost = next(t for t in bench["tags"] if t["name"] == "BT_LOST")
    assert lost["events"][0]["end"] == START + 48 * STEP and lost["shape"]
    tags = client.get(PREFIX + "workbench").json()["tags"]
    assert len([t for t in tags if t.get("group") == "Beta test bench"]) == 14
    series = client.get(PREFIX + "series", params=READINGS).json()["series"]
    assert series["BT_LOST"]["values"].count(None) == 48
    assert series["BT_STATUS"]["values"][0] == "SHUT IN"
    assert series["TP"]["values"][-1] is None
    assert client.get(PREFIX + "series", params={"well": 3, "tags": "TP,TP"}).status_code == 422


def test_formulas_and_mine(client):
    route = PREFIX + "formulas"
    made = client.post(route, json=FORMULA).json()
    assert made["library"] == "Mine" and made["id"].startswith("my-")
    entries = client.get(route).json()["formulas"]
    assert made in entries
    band = next(t for t in entries if t["id"] == "B04")
    assert band["one_stream"] and band["preload"] == {"stream": "TP", "well": 3}
    assert band["code_card"]["sql"] and band["tip"]["history"] and len(band["demo"]["input"]) == 120
    changed = route + "/" + made["id"]
    assert client.put(changed, json=FORMULA | {"formula": "X > 200"}).json()["demo"]["kind"] == "bool"
    result = client.post(changed + "/apply", json=APPLY).json()
    assert result["ok"] and result["outputs"][0]["values"][:2] == [False, True]
    assert client.put(route + "/B04", json=FORMULA).status_code == 403
    assert client.delete(route + "/001").status_code == 403
    assert client.post(route, json=FORMULA | {"formula": "X + TP"}).status_code == 422
    assert client.put(changed, json=FORMULA | {"formula": "X + 1\noutput(X)"}).status_code == 422
    assert client.delete(changed).json() == {"deleted": made["id"]}
    assert client.delete(changed).status_code == 404


def test_apply_and_reject_unknown_parameters(client):
    route = PREFIX + "formulas/B04/apply"
    good = client.post(route, json=APPLY | {"stream": "BT_HARD_DROP"}).json()
    assert good["ok"] and "X = BT_HARD_DROP" in good["code"]
    assert not client.post(route, json=APPLY | {"stream": "UNKNOWN"}).json()["ok"]
    assert client.post(route, json=APPLY | {"well": True}).status_code == 422
    assert client.post(route, json=APPLY | {"params": {"typo": 1}}).status_code == 422


def test_queries_and_attention(client):
    url = PREFIX + "queries"
    catalog = client.get(url).json()["queries"]
    assert len(catalog) >= 18 and all({"name", "question", "parameters", "sql", "example"} <= q.keys() for q in catalog)
    for q in catalog:
        params = q["example"]
        if "start" in params:
            assert START <= params["start"] < params["end"] <= END
            params.update(start=START, end=END)
        if "at" in params:
            params["at"] = END
        response = client.post(url + "/" + q["name"], json=params)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["count"] == len(body["rows"])
        if q["name"] == "Q17":
            assert not body["rows"]
    assert client.post(url + "/Q01", json={"well": 3, "sql": "SELECT 42"}).status_code == 422
    assert client.post(url + "/Q99", json={}).status_code == 422
    assert client.post(url + "/Q05", json={"params": "SELECT 42"}).status_code == 422
    response = client.get(PREFIX + "attention", params={"limit": 1}).json()
    assert response["count"] == 1 and "650" in response["assets"][0]["reason"]
    assert client.get(PREFIX + "attention", params={"limit": 0}).status_code == 422


def test_missing_database_is_visible_and_never_created(client, tmp_path, monkeypatch):
    route = PREFIX + "health"
    health = client.get(route).json()["services"]
    assert all(set(s) >= {"status", "last_seen", "lag_seconds", "name", "note"} for s in health)
    assert any(s["name"] == "SQLite" and s["status"] == "ok" for s in health)
    monkeypatch.setattr(app, "USERDATA", tmp_path)
    assert client.get(PREFIX + "attention").status_code == 503
    assert any(s["name"] == "SQLite" and s["status"] == "stopped" for s in client.get(route).json()["services"])
    assert not (tmp_path / "beta.db").exists()


def parse_events(response):
    assert response.status_code == 200 and "text/event-stream" in response.headers["content-type"]
    return [dict(line.split(": ", 1) for line in block.splitlines()) for block in response.text.strip().split("\n\n")]


def test_reconnect_after_penultimate_returns_one_reading(client):
    result = client.get(PREFIX + "stream", params=READINGS | {"speed": 60},
                        headers={"Last-Event-ID": str(END - 2 * STEP)})
    hello, last = parse_events(result)
    assert hello["event"] == "hello"
    assert json.loads(hello["data"]) == {"start": START, "step": STEP, "speed": 60}
    assert last["event"] == "reading" and int(last["id"]) == END - STEP
    values = json.loads(last["data"])["values"]
    assert values["TP"] is None and values["BT_STATUS"] == "RUNNING" and values["BT_LOST"] is not None


def test_heartbeats_preserve_last_id(client, monkeypatch):
    waits = []

    async def fake_sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(web, "sleep", fake_sleep)
    result = client.get(PREFIX + "stream", params=READINGS | {"speed": 20},
                        headers={"Last-Event-ID": str(END - 3 * STEP)})
    messages = parse_events(result)
    assert [r["event"] for r in messages] == ["hello", "reading", "quiet", "quiet", "reading"]
    assert waits == [15, 15, 15]
    assert [r.get("id") for r in messages] == [None, str(END - 2 * STEP), None, None, str(END - STEP)]


def test_stream_rejects_invalid_requests_before_opening(client):
    path = PREFIX + "stream"
    for params in ({"speed": 0}, {"tags": "missing"}, {"tags": "TP,"}, {"well": 27}):
        assert client.get(path, params=READINGS | params).status_code == 422
    assert client.get(path, params=READINGS, headers={"Last-Event-ID": "bad"}).status_code == 422

"""Calculated streams: save a result under a name, then use it like any measured stream."""
import pytest
from fastapi.testclient import TestClient

import app
from test_workbench import rough_field


def field_files(folder, n=1000):
    """Made-up readings for wells 3 and 5, so these tests run on a fresh copy with no data folder."""
    frames = rough_field(n).frames
    folder.mkdir()
    for d in (10003, 20003, 10005, 20005, 30001):
        frames[d].to_csv(folder / f"{d}.csv", index_label="dateTime", date_format="%Y-%m-%d %H:%M:%S")


@pytest.fixture
def api(tmp_path, monkeypatch):
    field_files(tmp_path / "data")
    monkeypatch.setattr(app, "DATA", tmp_path / "data")
    monkeypatch.setattr(app, "USERDATA", tmp_path / "userdata")
    app.load.cache_clear()
    web = TestClient(app.app)
    token = web.post("/zdapi/auth/login", params={"username": app.USER, "password": app.PASS, "companyId": app.COMPANY}).json()["token"]
    web.headers["Authorization"], web.params = f"Bearer {token}", {"companyId": app.COMPANY}

    def save(name, source, **more):
        return web.post("/sandbox/streams", json={"name": name, "source": source, "well": 3, **more})
    web.save = save
    yield web
    app.load.cache_clear()


DISTANCE = 'X = TP\nD = distance(X, "7d")\noutput("Distance", D)'


def values(web, name, well=3):
    return web.get("/sandbox/series", params={"well": well, "tags": name}).json()["series"][name]["values"]


def test_a_formula_runs_on_a_saved_result_three_deep(api):
    assert api.save("TP_DIST", DISTANCE).status_code == 201
    made = api.save("TP_DIST_RSI", 'X = TP_DIST\noutput("RSI", rsi(X, 6))').json()
    assert made["uses"] == ["TP_DIST"] and made["inputs"] == ["TP"] and made["group"] == "Calculated"
    assert api.save("THIRD", 'output("d", delta(TP_DIST_RSI, "1h"))').status_code == 201
    whole = api.post("/sandbox/calculations/preview", json={"source": 'output("d", delta(rsi(distance(TP, "7d"), 6), "1h"))', "params": {}, "well": 3}).json()
    assert values(api, "THIRD") == whole["outputs"][0]["values"] and any(v is not None for v in values(api, "THIRD"))


def test_it_works_everywhere_a_measured_stream_does(api):
    api.save("TP_DIST", DISTANCE, title="Tubing distance")
    tag = next(t for t in api.get("/sandbox/workbench").json()["tags"] if t["names"] == ["TP_DIST"])
    assert (tag["title"], tag["kind"], tag["type"]) == ("Tubing distance", "num", "CALC")
    done = api.post("/sandbox/formulas/B01/apply", json={"stream": "TP_DIST", "well": 5, "params": {}}).json()
    assert done["ok"] and done["stream"] == "TP_DIST"
    assert values(api, "TP_DIST", 3) != values(api, "TP_DIST", 5)  # it follows the well
    assert api.post("/sandbox/calculations/fleet", json={"source": 'output("v", TP_DIST)', "params": {}}).status_code == 200


def test_built_in_ones_are_listed_and_chart(api):
    built = {t["names"][0] for t in api.get("/sandbox/streams").json()["streams"] if t["built_in"]}
    assert built == {"DP", "LOADSPAN", "RATIO", "QBASE"}
    dp, tp, cp = (values(api, n) for n in ("DP", "TP", "CP"))
    assert dp[10] == pytest.approx(tp[10] - cp[10])


def test_changing_one_changes_everything_built_on_it(api):
    api.save("BASE", 'output("v", TP)')
    api.save("NEXT", 'output("v", BASE * 2)')
    before = values(api, "NEXT")
    assert api.put("/sandbox/streams/BASE", json={"name": "BASE", "source": 'output("v", CP)'}).status_code == 200
    assert values(api, "NEXT") != before and values(api, "NEXT")[10] == pytest.approx(2 * values(api, "CP")[10])


def test_circles_and_deletes_are_stopped(api):
    api.save("ONE", 'output("v", TP)')
    api.save("TWO", 'output("v", ONE)')
    circle = api.put("/sandbox/streams/ONE", json={"name": "ONE", "source": 'output("v", TWO)'})
    assert circle.status_code == 422 and "Circular" in circle.json()["detail"]["message"]
    refused = api.delete("/sandbox/streams/ONE")
    assert refused.status_code == 409 and "TWO" in refused.json()["detail"]
    assert api.delete("/sandbox/streams/TWO").status_code == 200 and api.delete("/sandbox/streams/ONE").status_code == 200


@pytest.mark.parametrize("name", ["TP", "tp_dist", "DP", "rsi", "eps", "TubingPressure"])
def test_names_in_use_are_refused(api, name):
    api.save("TP_DIST", DISTANCE)
    assert api.save(name, 'output("v", TP)').status_code == 409


@pytest.mark.parametrize("source", ['import os', 'output("v", NOPE)', 'D = TP', '__import__("os")', 'S = state(name="S", rules=[("A", TP > 0)])\noutput("S", S, type="state")'])
def test_bad_code_is_not_saved(api, source):
    assert api.save("BAD_ONE", source).status_code == 422
    assert all(t["built_in"] for t in api.get("/sandbox/streams").json()["streams"])


def test_sign_in_is_needed():
    assert TestClient(app.app).get("/sandbox/streams", params={"companyId": app.COMPANY}).status_code == 401

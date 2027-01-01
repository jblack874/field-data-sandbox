"""Workbench tests: the calculation engine, the 200 formulas, saved items and the web routes."""
import json
import math
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import app as server
from calc.data import ALIASES, DERIVED, Field, compressor_for
from calc.engine import evaluate, explain, report
from calc.functions import REGISTRY
from calc.storage import Storage
from calc.templates import catalog
from calc.values import CalcError
from formula_reference import Reference

T0 = pd.Timestamp("2026-06-01")
MIN15 = 900_000  # ms


def field_of(frames):
    return Field(server.DEVICES, server.TAGS, lambda d: frames.get(d["id"]))


def pressure(values, times=None):
    """One rodlift whose DP (tubing minus casing) equals values."""
    index = times if times is not None else pd.date_range(T0, periods=len(values), freq="15min")
    return field_of({20001: pd.DataFrame({"F7": np.asarray(values, dtype=float) + 100, "F8": 100.0}, index=index)})


def out(source, field, name="X", **kw):
    return next(o["values"] for o in report(evaluate(field, source, 1, **kw))["outputs"] if o["name"] == name)


# ---------------------------------------------------------------- section 16 acceptance test

RAW = [80, 80, 80, 80, 80, 160, 120, 40, 40, 120, 160, 20, 20]
AVERAGE = [None, None, None, 80, 80, 100, 110, 100, 90, 80, 90, 85, 80]
STATES = ["UNKNOWN"] * 4 + ["NORMAL"] * 2 + ["HIGH"] * 6 + ["NORMAL"]
ACCEPT = """
AVG4 = rolling_avg(DP, "4obs", min_coverage=1)
HIGH = hysteresis(AVG4, enter=100, clear=85, enter_for="2obs", clear_for="2obs")
S = state(name="Acceptance", rules=[("HIGH", HIGH), ("NORMAL", True)])
alarm(name="High differential", when=S == "HIGH", message="High")
output("AVG4", AVG4)
output("S", S, type="state")
overlay_state(S, style="background_and_ribbon")
"""


def names(result):
    s = result["states"][0]
    return [i["state"] for i in s["intervals"] for _ in range((i["end"] - i["start"]) // MIN15)]


def test_acceptance_table():
    result = report(evaluate(pressure(RAW), ACCEPT, 1))
    assert result["outputs"][0]["values"] == AVERAGE
    assert names(result) == STATES
    start = int(T0.timestamp()) * 1000
    high = next(i for i in result["states"][0]["intervals"] if i["state"] == "HIGH")
    assert (high["start"], high["end"]) == (start + 6 * MIN15, start + 12 * MIN15)  # 01:30 up to, not including, 03:00
    [alarm] = result["alarms"]
    assert (alarm["start"], alarm["end"]) == (high["start"], high["end"])


def test_acceptance_limits_on_the_chart():
    lines = report(evaluate(pressure(RAW), ACCEPT, 1))["overlays"][0]["thresholds"]
    assert {(t["output"], t["role"], t["value"]) for t in lines} == {("AVG4", "enter", 100), ("AVG4", "clear", 85)}


def test_acceptance_counters_reset_in_the_deadband():
    run = evaluate(pressure(RAW), ACCEPT, 1)
    timers = [next(r["timer"] for r in explain(run.states[0], i, run.times)["rules"] if r["state"] == "HIGH") for i in range(len(RAW))]
    # 01:15 to 03:00. A reading of 90 sits between the limits, so it sets both counters back to zero.
    assert [t["above"] for t in timers[5:]] == [1, 2, 2, 0, 0, 0, 0, 0]  # stops at the two it needs
    assert [t["below"] for t in timers[5:]] == [0, 0, 0, 0, 1, 0, 1, 2]


def test_repeating_gives_the_same_alarms_and_no_duplicates():
    field = pressure(RAW)
    a, b = (report(evaluate(field, ACCEPT, 1)) for _ in range(2))
    assert a == b and len({x["id"] for x in a["alarms"]}) == len(a["alarms"]) == 1


def test_replay_equals_the_full_run():
    """Running with only the readings known so far gives the same answer the chart shows at that point of a replay."""
    for n in range(1, len(RAW) + 1):
        result = report(evaluate(pressure(RAW[:n]), ACCEPT, 1))
        assert names(result) == STATES[:n] and result["outputs"][0]["values"] == AVERAGE[:n]


def test_missing_reading_while_active_does_not_clear_or_close():
    code = 'H = hysteresis(DP, enter=100, clear=85, enter_for="2obs", clear_for="2obs", initial="clear", gaps="restart")\nS = state(name="S", rules=[("HIGH", H), ("NORMAL", True)])\nalarm(name="A", when=S == "HIGH")\noutput("S", S)'
    result = report(evaluate(pressure([80, 120, 120, 120, math.nan, 80, math.nan, 80, 80]), code, 1))
    assert names(result) == ["NORMAL", "NORMAL", "HIGH", "HIGH", "UNKNOWN", "HIGH", "UNKNOWN", "HIGH", "NORMAL"]
    [alarm] = result["alarms"]
    assert alarm["missing"] == 2 and alarm["end"] == int(T0.timestamp()) * 1000 + 8 * MIN15


def test_missing_reading_while_pending_restarts_the_count():
    code = 'output("X", hysteresis(DP, enter=100, clear=85, enter_for="3obs", initial="clear", gaps="restart"))'
    assert out(code, pressure([80, 120, 120, math.nan, 120, 120, 120])) == [False, False, False, None, False, False, True]


def test_stale_data():
    code = 'output("X", is_stale(TP, "30m"))'
    assert out(code, pressure([1, math.nan, math.nan, math.nan, math.nan, 5])) == [False, False, False, True, True, False]


def test_state_is_unknown_when_a_more_serious_rule_is_unknown():
    code = 'S = state(name="S", rules=[("BAD", DP > 100), ("NORMAL", True)])\noutput("S", S)'
    assert names(report(evaluate(pressure([80, math.nan, 120]), code, 1))) == ["NORMAL", "UNKNOWN", "BAD"]


def test_minimum_time_in_state_yields_only_to_a_more_serious_rule():
    code = 'S = state(name="S", rules=[("BAD", DP > 100), ("WATCH", DP > 50), ("NORMAL", True)], min_dwell="1h")\noutput("S", S)'
    assert names(report(evaluate(pressure([60, 10, 120, 10, 10, 10, 10, 10]), code, 1))) == ["WATCH", "WATCH", "BAD", "BAD", "BAD", "BAD", "NORMAL", "NORMAL"]


# ---------------------------------------------------------------- data handling through the real file reader

@pytest.fixture
def folder(tmp_path, monkeypatch):
    for name in ("data", "answer_key"):
        (tmp_path / name).mkdir()
    (tmp_path / "answer_key/key.csv").write_text("secret-answers")
    monkeypatch.setattr(server, "DATA", tmp_path / "data")
    monkeypatch.setattr(server, "USERDATA", tmp_path / "userdata")
    server.load.cache_clear()
    yield tmp_path / "data"
    server.load.cache_clear()


def test_duplicate_late_and_odd_minute_readings(folder):
    (folder / "20001.csv").write_text("dateTime,F7,F8\n2026-06-01 00:30:00,103,0\n2026-06-01 00:00:00,100,0\n2026-06-01 00:15:00,101,0\n"
                                      "2026-06-01 00:15:00,102,0\n2026-06-01 01:07:00,104,0\n")
    field = Field(server.DEVICES, server.TAGS, lambda d: server.channel(d, "sv"))
    # Out of order is sorted, a repeated time keeps its last value, 01:07 belongs to the 01:00 slot, and 00:45 stays empty.
    assert out('output("X", TP)', field) == [100, 102, 103, None, 104]


# ---------------------------------------------------------------- every formula, against a second evaluator

N = 760  # a little over 7 days, so QBASE has history
LONG = {"B33": 2300, "B31": 1100, "B27": 2300, "B29": 2300, "B30": 2300, "B08": 2300, "B11": 2300, "028": 2300, "029": 2300, "040": 2300}  # these need weeks of history


def rough_field(N):
    """All 25 wells with gaps, flat spots, zeros, spikes and flickering text."""
    rng, frames = np.random.default_rng(7), {}
    index = pd.date_range(T0, periods=N, freq="15min")
    for d in server.DEVICES:
        columns = {}
        for f in server.TAGS[d["typeCode"]]["fields"]:
            if f["dataType"] == "NUMBER":
                x = float(f["sample"]) * (1 + 0.05 * np.sin(np.arange(N) / 15 + d["id"]) + rng.normal(0, 0.03, N))
                x[300:340] = x[300]       # stuck
                x[500:504] = 0            # zeros, for division
                x[rng.integers(0, N, 4)] *= 3
                x[rng.random(N) < 0.03] = np.nan
                x[600:630] = np.nan       # a long gap
            elif f["dataType"] == "BOOLEAN":
                x = pd.array(rng.random(N) < 0.1, dtype="boolean").astype("object")
            else:
                pool = {"FLOWING": ["FLOWING", "SHUT_IN"], "PUMPING": ["PUMPING", "IDLE"], "RUNNING": ["RUNNING", "DOWN"]}.get(f["sample"], [f["sample"], "OTHER"])
                x = np.where((np.arange(N) // 37) % 4 == 3, pool[1], pool[0]).astype(object)
                x[rng.random(N) < 0.02] = None
            columns[f["id"]] = x
        frames[d["id"]] = pd.DataFrame(columns, index=index)
    return SimpleNamespace(frames=frames, field=field_of(frames), n=N)


@pytest.fixture(scope="module")
def rough():
    return rough_field(N)


def listed(column):
    return [None if v is None or v is pd.NA or v != v else bool(v) if isinstance(v, (bool, np.bool_)) else v if isinstance(v, str) else float(v) for v in column]


def reference_for(rough):
    ids = {"MTR": 10001, "POC": 20001, "CMP": 30001}
    streams = {name: listed(rough.frames[ids[t.split(".")[0]]][t.split(".")[1]]) for name, t in ALIASES.items()}

    def members(tag, skip_self):
        kind, column = tag.split(".")
        wells = [w for w in range(1, 26) if compressor_for(w) == 30001 and not (skip_self and w == 1)]
        devices = {{"MTR": 10000 + w, "POC": 20000 + w, "CMP": 30001}[kind] for w in wells}
        return [listed(rough.frames[d][column]) for d in sorted(devices)]
    return Reference(streams, DERIVED, members, rough.n)


@pytest.fixture(scope="module")
def by_length():
    made = {}

    def get(n):
        if n not in made:
            data = rough_field(n)
            made[n] = (data.field, reference_for(data))
        return made[n]
    return get


@pytest.mark.parametrize("template", catalog(), ids=lambda t: t["id"])
def test_formula_matches_the_second_evaluator(template, by_length):
    field, reference = by_length(LONG.get(template["id"], N))
    got, want = out(template["code"], field, template["name"]), reference.run(template["code"])
    assert any(v is not None for v in got), "never gives a value"
    for i, (a, b) in enumerate(zip(got, want, strict=True)):
        if a is None or b is None or isinstance(a, bool):
            assert a == b, f"reading {i}: {a} against {b}"
        else:
            assert a == pytest.approx(b, rel=1e-6, abs=1e-6), f"reading {i}"


# ---------------------------------------------------------------- no function may look ahead

def test_no_function_looks_ahead(rough):
    """Cut the data off at several points. Everything before the cut must stay as it was."""
    special = {"parameter", "output", "state", "state_style", "overlay_state", "alarm", "calc", "group", "tag"}
    examples = {f.name: f.example for f in REGISTRY.values() if f.name not in special}
    code = "X = TP\n" + "\n".join(f'output("{n}", {e})' for n, e in examples.items()).replace("DP_DEV", "DP")
    blocks = [code.splitlines()[i:i + 50] for i in range(1, len(examples) + 1, 50)]
    for block in blocks:
        source = "X = TP\n" + "\n".join(block)
        whole = {o["name"]: o["values"] for o in report(evaluate(rough.field, source, 1))["outputs"]}
        for cut in (1, 97, 503, 615, 701):
            short = field_of({k: f.iloc[:cut] for k, f in rough.frames.items()})
            for o in report(evaluate(short, source, 1))["outputs"]:
                a, b = o["values"], whole[o["name"]][:cut]
                assert [v is None for v in a] == [v is None for v in b], (o["name"], cut)
                known = [(x, y) for x, y in zip(a, b) if x is not None]
                assert all(x == y or (not isinstance(x, str) and math.isclose(x, y, rel_tol=1e-7, abs_tol=1e-6)) for x, y in known), (o["name"], cut)


# ---------------------------------------------------------------- the language refuses anything unsafe

@pytest.mark.parametrize("source", [
    "import os", "from os import path", "__import__('os')", "open('answer_key/key.csv')", "eval('1')", "exec('1')", "TP.__class__", "(1).__class__", "TP[0]", "x = lambda: 1",
    "for i in 1: pass", "while True: pass", "[x for x in 1]", "f'{TP}'", "class A: pass", "globals()", "getattr(TP, 'data')", "print(1)", "x = {1: 2}", "x: int = 1", "del TP",
    "try:\n    x = 1\nexcept: pass", "with TP: pass", "async def f():\n    return 1", "@abs\ndef f():\n    return 1", "def f():\n    import os\n    return 1", "x = (y := 1)", "assert True",
    "max(*TP)", "round(**TP)", "x = 1 if TP else 2", "x = " + "-" * 90 + "1", "x = 1\n" * 5000, "x = 9 ** 9 ** 9 ** 9\noutput('X', x + undefined)", "x = '\x00'",
    "def f(a):\n    return f(a)\nx = f(1)", "x = 0\n" * 2 + "output('X', rolling_avg(TP, '999d'))", "x = " + "9" * 5000])
def test_refused(source):
    with pytest.raises(CalcError) as caught:
        evaluate(pressure(RAW), source, 1)
    assert caught.value.message


def test_runaway_nesting_is_stopped():
    doubling = "def f0(a):\n    return a + a\n" + "".join(f"def f{i}(a):\n    return f{i-1}(a) + f{i-1}(a)\n" for i in range(1, 30)) + "x = f29(TP)"
    with pytest.raises(CalcError, match="too much work"):
        evaluate(pressure(RAW), doubling, 1)


def test_errors_name_the_line_and_suggest():
    with pytest.raises(CalcError) as caught:
        evaluate(pressure(RAW), "A = TP\n\nB = A - CPP", 1)
    assert caught.value.line == 3 and caught.value.column == 9 and "CP" in caught.value.hint


def test_units_and_warnings(rough):
    run = evaluate(rough.field, "A = TP - CP\nB = TP + PATM\nC = TP - B\nD = TP + DT\noutput('A', A)\noutput('B', B)", 1)
    assert (run.env["A"].unit, run.env["B"].unit) == ("psi", "PSIA")
    assert [w["line"] for w in run.warnings] == [3, 4]


# ---------------------------------------------------------------- web routes

@pytest.fixture
def api(folder, rough):
    for d in (10001, 20001, 20002, 30001):
        rough.frames[d].to_csv(folder / f"{d}.csv", index_label="dateTime", date_format="%Y-%m-%d %H:%M:%S")
    client = TestClient(server.app)
    client.params = {"companyId": "000"}
    reply = client.post("/zdapi/auth/login", params={"username": server.USER, "password": server.PASS})
    client.headers["Authorization"] = "Bearer " + reply.json()["token"]
    return client


CODE = 'LIMIT = parameter("Limit", 90)\nDP2 = TP - CP\noutput("DP2", DP2)\nS = state(name="S", rules=[("HIGH", DP2 > LIMIT), ("NORMAL", True)])\noutput("S", S)\nalarm(name="High", when=S == "HIGH", acknowledge=True)'


def save(api, name, source=CODE, **more):
    return api.post("/sandbox/calculations", json={"name": name, "source": source, **more})


def test_every_route_needs_a_token(api):
    del api.headers["Authorization"]
    for path, methods in [(r.path, r.methods) for r in server.app.routes if getattr(r, "path", "").startswith("/sandbox")]:
        for method in methods - {"HEAD", "OPTIONS"}:
            url = path.replace("{calc_id}", "1").replace("{event_id}", "0" * 16)
            assert api.request(method, url).status_code == 401, (method, path)


def test_preview_and_errors(api):
    good = api.post("/sandbox/calculations/preview", json={"source": CODE}).json()
    assert good["ok"] and good["count"] == N and good["alarms"]
    bad = api.post("/sandbox/calculations/preview", json={"source": "A = TP -"})
    assert bad.status_code == 200 and not bad.json()["ok"] and bad.json()["errors"][0]["line"] == 1
    assert api.post("/sandbox/calculations/preview", json={"source": "A = TPP"}).json()["errors"][0]["hint"]


def test_save_revise_and_read_back_after_restart(api):
    one = save(api, "Watch", params={"Limit": 95}).json()
    assert one["revision"] == 1 and one["valid"]
    put = lambda source, note="": api.put(f"/sandbox/calculations/{one['id']}", json={"name": "Watch", "source": source, "params": {"Limit": 95}, "note": note}).json()
    assert put(CODE)["revision"] == 1  # nothing changed, so no new revision
    assert put(CODE + "\n# two", "second")["revision"] == 2
    assert put(CODE)["revision"] == 3  # going back is a new revision, history stays
    assert [r["revision"] for r in api.get(f"/sandbox/calculations/{one['id']}/revisions").json()["revisions"]] == [3, 2, 1]
    assert api.get(f"/sandbox/calculations/{one['id']}", params={"revision": 2}).json()["source"].endswith("# two")
    assert Storage(server.USERDATA / "workbench.db").get(one["id"])["revision"] == 3
    assert save(api, "Watch").status_code == 409


def test_chained_calculations_keep_saved_limits_and_block_loops(api):
    first = save(api, "First", 'K = parameter("K", 1)\noutput("K TP", TP * K)', params={"K": 10}).json()
    second = save(api, "Second", 'output("Sum", calc("First", "K TP") + 0)').json()
    history = lambda c, name: api.get(f"/sandbox/calculations/{c['id']}/history").json()["outputs"][name]["values"]
    assert history(second, "Sum") == history(first, "K TP")
    loop = api.put(f"/sandbox/calculations/{first['id']}", json={"name": "First", "source": 'output("K TP", calc("Second", "Sum"))'})
    assert loop.status_code == 422 and "Circular" in loop.json()["detail"]["message"]
    assert api.delete(f"/sandbox/calculations/{first['id']}").status_code == 409
    assert api.get(f"/sandbox/calculations/{first['id']}/dependencies").json()["usedBy"] == ["Second"]
    assert api.delete(f"/sandbox/calculations/{second['id']}").status_code == 200


def test_explain_compare_and_fleet(api):
    preview = api.post("/sandbox/calculations/preview", json={"source": CODE}).json()
    high = next(i for i in preview["states"][0]["intervals"] if i["state"] == "HIGH")
    why = api.post("/sandbox/states/explain", json={"source": CODE, "state": "S", "time": high["start"]}).json()
    assert why["state"] == "HIGH" and why["rules"][0]["result"] is True and "90" in why["why"]
    pair = api.post("/sandbox/calculations/compare", json={"a": {"source": CODE}, "b": {"source": CODE, "params": {"Limit": 1000}}}).json()
    assert pair["disagreements"] and pair["b"]["share"].get("HIGH", 0) == 0
    assert math.isclose(pair["disagreeShare"], pair["a"]["share"]["HIGH"], abs_tol=1e-3)
    wells = api.post("/sandbox/calculations/fleet", json={"source": CODE}).json()["wells"]
    assert [w["ok"] for w in wells[:3]] == [True, True, True] and len(wells) == 25


def test_history_reply_can_be_cut_without_changing_values(api):
    c = save(api, "Avg", 'output("A", rolling_avg(TP, "24h"))').json()
    whole = api.get(f"/sandbox/calculations/{c['id']}/history").json()
    a, b = whole["start"] + 200 * MIN15, whole["start"] + 300 * MIN15
    part = api.get(f"/sandbox/calculations/{c['id']}/history", params={"start": a, "end": b}).json()
    assert part["outputs"]["A"]["values"] == whole["outputs"]["A"]["values"][200:300] and part["start"] == a
    assert api.get(f"/sandbox/calculations/{c['id']}/latest").json()["outputs"]["A"]["value"] == whole["outputs"]["A"]["values"][-1]


def test_acknowledging_never_changes_the_alarm(api):
    save(api, "Watch")
    ask = {"source": CODE, "name": "Watch"}
    before = api.post("/sandbox/calculations/preview", json=ask).json()
    event = before["alarms"][0]["id"]
    assert api.post(f"/sandbox/alarms/{event}/acknowledge", json={"calculation": "Watch"}).status_code == 200
    after = api.post("/sandbox/calculations/preview", json=ask).json()
    assert after["alarms"][0].pop("acknowledged") and not before["alarms"][0].pop("acknowledged")
    assert after["alarms"] == before["alarms"] and after["states"] == before["states"]
    assert api.post("/sandbox/alarms/../acknowledge", json={"calculation": "Watch"}).status_code in (400, 404, 405)


def test_layouts_and_backup(api):
    assert api.put("/sandbox/layouts", json={"name": "Mine", "body": {"axes": [1]}}).status_code == 200
    assert api.get("/sandbox/layouts").json()["layouts"][0]["body"] == {"axes": [1]}
    assert api.delete("/sandbox/layouts", params={"name": "Mine"}).json() == {"deleted": True}
    save(api, "Watch", params={"Limit": 95})
    bundle = api.get("/sandbox/calculations/export").json()
    bundle["calculations"].append({"name": "New", "source": CODE})
    assert api.post("/sandbox/calculations/import", json=bundle).json() == {"added": ["New"], "skipped": ["Watch"]}


def test_answer_key_and_user_files_are_never_served(api):
    for path in ("/static/../answer_key/key.csv", "/static/%2e%2e/answer_key/key.csv", "/static/..%2fanswer_key/key.csv", "/answer_key/key.csv", "/userdata/workbench.db", "/static/../app.py"):
        reply = api.get(path)
        assert reply.status_code in (400, 403, 404), path
        assert "secret-answers" not in reply.text
    preview = json.dumps(api.post("/sandbox/calculations/preview", json={"source": 'output("X", tag("20001", "../answer_key"))'}).json())
    assert "secret-answers" not in preview


def test_page_is_served_and_local(api):
    page = api.get("/workbench")
    assert page.status_code == 200 and "Workbench" in page.text
    for path in ("workbench.js", "workbench.css", "vendor/codemirror/codemirror.js", "vendor/codemirror/LICENSE"):
        assert api.get("/static/" + path).status_code == 200, path


def test_pandas_client(api, monkeypatch):
    import workbench_client
    save(api, "Watch")
    monkeypatch.setattr(workbench_client.requests, "Session", lambda: TestClient(server.app))
    wb = workbench_client.Workbench(base="http://testserver")
    frame, states = wb.history("Watch"), wb.states("Watch")
    assert frame.index[0] == T0 and len(frame) == N and list(frame) == ["DP2", "S"]
    assert states["start"].iloc[0] == T0 and set(frame["S"]) == set(states["state"])
    assert len(wb.alarms("Watch")) and wb.saved()["name"].tolist() == ["Watch"]


def test_my_formula_round_trip(api):
    body = dict(name='Joe "TP"', formula='abs(X - rolling_avg(X, "2h"))', unit="psi",
                description="Distance from average", tip={"high":"Strong deviation"})
    url = "/sandbox/formulas"
    entry = api.post(url, json=body).json()
    assert entry["library"] == "Mine" and entry["id"].startswith("my-")
    assert entry in api.get(url).json()["formulas"]
    key = url + "/" + entry["id"]
    assert api.post(key + "/apply", json={"stream":"CP","well":1}).json()["ok"]
    assert api.put(key, json=body | {"formula":"X > 10"}).json()["demo"]["kind"] == "bool"
    for expr in ["TP", "X + TP", 'tag(20001,"F7") + X', 'X.__class__', 'X\nimport os', "1/0", 'X + 1; X']:
        assert api.put(key, json=body | {"formula":expr}).status_code == 422
    assert api.delete(key).status_code == 200
    assert api.delete(key).status_code == 404
    for shipped in ["B01", "001"]:
        assert api.delete(url+"/"+shipped).status_code == api.put(url+"/"+shipped, json=body).status_code == 403


def test_every_single_stream_on_all_wells(by_length):
    items = [t for t in catalog() if t["one_stream"]]
    assert len(items) >= 64
    assert len([t for t in items if t["library"] == "Default"]) == 53
    for item in items:
        assert len(item["demo"]["input"]) == len(item["demo"]["output"]) == 120
        field, _ = by_length(LONG.get(item["id"], N))
        for well in range(1, 26):
            result, = evaluate(field, item["code"], well).outputs.values()
            assert any(v is not None for v in report_values(result)), (well, item["id"])


def report_values(result):
    from calc.engine import plain
    return plain(result)

def test_missing_pauses_by_default():
    code = 'output("X", hysteresis(DP, enter=100, clear=85, enter_for="3obs", initial="clear"))'
    x = pressure([80,120,120,math.nan,120,120,120])
    expected = [False,False,False,None,True,True,True]
    assert out(code,x)==expected
    assert out('output("X",hold_for(DP >= 100,"30m"))',x)==expected
    assert out('output("X",hold_for(DP >= 100,"30m",gaps="restart"))',x)[4:]==[False,False,True]
    with pytest.raises(CalcError):
        out('output("X",hold_for(DP >= 100,"30m",gaps="ignore"))',x)

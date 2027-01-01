"""Run the checked-in examples, including sign-in. Never execute user-provided code cards."""
import ast
import json
import sqlite3
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import app
from calc.engine import evaluate, plain
from calc.templates import catalog
from db.load import connect, load

WELLS = (3, 11, 24)
FORMULAS = tuple(f"B{i:02d}" for i in range(1, 12))
CARDS = {key: json.loads((app.ROOT / "calc/code_cards" / f"{key}.json").read_text(encoding="utf-8"))
         for key in FORMULAS}
BASE = "http://127.0.0.1:8001"


@pytest.fixture(scope="module")
def field(tmp_path_factory):
    """Distinct tubing histories with enough valid readings for B08 and a prolonged rare event for B11."""
    times = pd.date_range("2026-01-01", periods=18 * 96, freq="15min")
    frames = {}
    for well in WELLS:
        values = 200 + well + np.random.default_rng(well).normal(0, 0.3, len(times))
        values[200:232] = values[199]          # frozen
        values[1600:1630] = values[1599] - 2 * np.arange(1, 31)
        values[0] = values[-1] = np.nan      # missing edges still occupy slots
        values[80:82] = values[600:616] = values[1000:1017] = values[1550] = np.nan
        frames[20000 + well] = pd.DataFrame({"F7": values}, index=times)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(app.field, "frame_for", lambda device: frames.get(device["id"]))
        mp.setattr(app, "USERDATA", tmp_path_factory.mktemp("saved"))
        mp.setattr(app, "USER", "demo")
        mp.setattr(app, "PASS", "demo")
        mp.setattr(app, "COMPANY", "000")
        mp.setattr(app, "tokens", {})
        mp.setattr(app, "hits", {})
        yield app.field


@pytest.fixture(scope="module")
def web(field):
    with TestClient(app.app, base_url=BASE) as client:
        yield client


@pytest.fixture(scope="module")
def tables(tmp_path_factory, field):
    db = connect(tmp_path_factory.mktemp("db") / "beta.db")
    try:
        db.row_factory = sqlite3.Row
        load(db, field, {"TP"})
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module", params=WELLS)
def well(request):
    return request.param


@pytest.fixture(scope="module", params=FORMULAS)
def formula(request):
    return request.param


@pytest.fixture(scope="module")
def library(field, well, formula):
    template = next(t for t in catalog() if t["id"] == formula)
    result, = evaluate(field, template["code"], well).outputs.values()
    assert np.isfinite(result.data).any(), f"{formula} never finished warm-up"
    if result.kind == "bool":
        assert set(result.data[np.isfinite(result.data)]) == {0.0, 1.0}
    return result


def compare(values, library, *, sql=False):
    """A false condition, an unknown condition and a number are three different things."""
    assert len(values) == len(library.data)
    if library.kind == "bool":
        known = [v for v in values if not pd.isna(v)]
        if sql:
            assert all(type(v) is int and v in (0, 1) for v in known)
        else:
            assert all(isinstance(v, (bool, np.bool_)) for v in known)
        assert [None if pd.isna(v) else bool(v) for v in values] == plain(library)
    else:
        np.testing.assert_allclose(np.asarray(values, dtype=float), library.data,
                                   rtol=1e-9, atol=1e-9, equal_nan=True)


def test_all_cards_are_in_the_library(formula):
    card = CARDS[formula]
    template = next(t for t in catalog() if t["id"] == formula)
    assert template["library"] == "Beta" and template["code_card"] == card
    assert set(card) == {"formula_id", "sandbox", "python", "python_note", "endpoint", "sql", "sql_params"}
    assert card["formula_id"] == formula
    assert card["sql_params"] == {"well": 3, "tag": "TP"}


def test_python_block_matches_the_library(formula, field, well, library):
    source = CARDS[formula]["python"]
    assert len(source.splitlines()) < 45
    definitions = [n.name for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)]
    space = {}
    exec(source, space)
    readings = field.frame_for(field.devices[20000 + well])["F7"]
    result = space[definitions[-1]](readings.copy())
    assert isinstance(result, pd.Series) and result.index.equals(readings.index)
    compare(result.tolist(), library)


def test_endpoint_block_signs_in_and_runs_apply(formula, web, well, library):
    # Route the example's HTTP calls to the actual app in this process.
    source = CARDS[formula]["endpoint"]
    assert '"well": 3' in source
    space = {}
    with patch("requests.post", side_effect=web.post) as post:
        exec(source.replace('"well": 3', f'"well": {well}'), space)
    assert [c.args[0] for c in post.call_args_list] == [
        f"{BASE}/zdapi/auth/login", f"{BASE}/sandbox/formulas/{formula}/apply"]
    assert space["reply"]["ok"] and space["reply"]["well"] == well
    assert space["reply"]["stream"] == "TP"
    # The API rounds numeric output for the chart. Compare at that exact precision.
    assert space["values"] == plain(library)
    if library.kind == "bool":
        compare(space["values"], library)


def test_sql_block_matches_the_library(formula, field, well, tables, library):
    card = CARDS[formula]
    readings = field.frame_for(field.devices[20000 + well])["F7"]
    closes = readings.index.as_unit("ms").asi8 + 900_000
    params = card["sql_params"] | {"well": well, "start": int(closes[0]), "end": int(closes[-1])}
    rows = tables.execute(card["sql"], params).fetchall()
    np.testing.assert_array_equal([r["close_ts"] for r in rows], closes)
    np.testing.assert_allclose(np.array([r["reading"] for r in rows], dtype=float), readings, equal_nan=True)
    np.testing.assert_array_equal([r["reading_count"] for r in rows], readings.notna().astype(int))
    compare([r[3] for r in rows], library, sql=True)
    short = params | {"start": int(closes[1550]), "end": int(closes[1620])}
    assert tables.execute(card["sql"], short).fetchall() == rows[1550:1621]


def test_sandbox_block_matches_the_library(formula, field, well, library):
    result, = evaluate(field, CARDS[formula]["sandbox"], well).outputs.values()
    assert result.kind == library.kind
    np.testing.assert_array_equal(result.data, library.data)


def test_loading_twice_changes_nothing(tables, field):
    before = tables.execute("SELECT * FROM signal_state ORDER BY tag_id, close_ts").fetchall()
    assert before
    load(tables, field, {"TP"})
    assert tables.execute("SELECT * FROM signal_state ORDER BY tag_id, close_ts").fetchall() == before

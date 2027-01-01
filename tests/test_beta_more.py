"""Synthetic checks for the second group of Beta formulas, including the posted code cards."""
import ast
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import app
from calc.beta_more import WELL_TAGS, compute_extra, moves, snapshots
from calc.engine import evaluate, plain
from calc.functions import REGISTRY
from calc.templates import catalog
from calc.values import CalcError
from db.load import connect, load

NEW = {t["id"]: t for t in catalog() if t["library"] == "Beta" and int(t["id"][1:]) >= 12}


def history(seed, days):
    rng = np.random.default_rng(seed)
    n = days * 96
    tp = rng.normal(200, 0.5, n)
    cp = rng.normal(120, 0.25, n)
    for i in range(60, n, 96):
        duration = 20 if i < n // 2 else 6
        tp[i - 1:i + 4] = np.linspace(200, 188, 5)
        tp[i + 4:i + 4 + duration] = np.linspace(188, 200, duration + 1)[1:]
    return tp, cp


@pytest.fixture(scope="module")
def examples(tmp_path_factory):
    tp, cp = history(41, 20)
    tp[9] = tp[85:87] = tp[190:207] = tp[1449] = np.nan
    cp[46:49] = np.nan
    stamps = pd.date_range("2026-01-01", periods=len(tp), freq="15min")
    frame = pd.DataFrame({"F7": tp, "F8": cp}, index=stamps)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(app.field, "frame_for", lambda d: frame if d["id"] == 20003 else None)
        mp.setattr(app, "USERDATA", tmp_path_factory.mktemp("saved"))
        mp.setattr(app, "USER", "demo")
        mp.setattr(app, "PASS", "demo")
        mp.setattr(app, "COMPANY", "000")
        mp.setattr(app, "tokens", {})
        mp.setattr(app, "hits", {})
        with TestClient(app.app, base_url="http://127.0.0.1:8001") as web:
            yield web, frame, compute_extra({"TP": tp, "CP": cp}, "TP")


@pytest.fixture(scope="module")
def tables(examples, tmp_path_factory):
    db = connect(tmp_path_factory.mktemp("db") / "beta.db")
    try:
        load(db, app.field, {"TP", "CP"})
        yield db
    finally:
        db.close()


@pytest.mark.parametrize("key", NEW)
def test_more_cards(examples, key):
    web, frame, loaded = examples
    item, card = NEW[key], NEW[key]["code_card"]
    assert card["formula_id"] == key
    assert all(item["tip"][field] for field in ("high", "low", "history", "misleads"))
    assert item["one_stream"] == (key not in ("B28", "B29", "B36", "B37", "B38"))
    assert len(card["python"].splitlines()) < 45
    result, = evaluate(app.field, item["code"], 3).outputs.values()
    sandbox, = evaluate(app.field, card["sandbox"], 3).outputs.values()
    np.testing.assert_array_equal(result.data, sandbox.data)
    np.testing.assert_allclose(loaded[key], result.data, rtol=1e-9, atol=1e-9, equal_nan=True)
    assert np.isfinite(result.data).any()
    # Only run examples maintained in the repository. No text from a request is executed.
    names = [n.name for n in ast.parse(card["python"]).body if isinstance(n, ast.FunctionDef)]
    space = {}
    exec(card["python"], space)
    args = [frame.F7] if item["one_stream"] else [frame.F7, frame.F8]
    got = space[names[-1]](*args)
    assert got.index.equals(frame.index)
    if result.kind == "bool":
        assert [None if pd.isna(v) else bool(v) for v in got] == plain(result)
    else:
        np.testing.assert_allclose(got, result.data, rtol=1e-9, atol=1e-9, equal_nan=True)
    with patch("requests.post", side_effect=web.post) as post:
        exec(card["endpoint"], space)
    assert post.call_count == 2 and space["reply"]["ok"]
    assert space["values"] == plain(result)


@pytest.mark.parametrize("key", NEW)
def test_more_sql(examples, tables, key):
    _, frame, loaded = examples
    card = NEW[key]["code_card"]
    closes = frame.index.as_unit("ms").asi8 + 900_000
    params = card["sql_params"] | {"start": int(closes[0]), "end": int(closes[-1])}
    rows = tables.execute(card["sql"], params).fetchall()
    np.testing.assert_array_equal([r[0] for r in rows], closes)
    np.testing.assert_allclose(np.array([r[1] for r in rows], dtype=float), frame.F7, equal_nan=True)
    np.testing.assert_allclose(np.array([r[3] for r in rows], dtype=float), loaded[key],
                               rtol=1e-9, atol=1e-9, equal_nan=True)


def test_every_new_formula_is_causal_and_observes_missing_values():
    x, y = history(1, 7)
    x[310:335] = np.nan
    y[310:335] = np.nan
    full = compute_extra({"TP": x, "CP": y}, "TP")
    assert set(full) == set(NEW)
    for key, values in full.items():
        assert np.isnan(values[310:335]).all(), key
    for n in (1, 62, 75, 397, 555):
        short = compute_extra({"TP": x[:n], "CP": y[:n]}, "TP")
        for key in full:
            np.testing.assert_allclose(full[key][:n], short[key], equal_nan=True, err_msg=key)


def test_recovery_time_uses_the_extreme_and_counts_each_completion_once():
    x, _ = history(1, 12)
    x[54:60] = 200
    first = moves(x)[0]
    assert (first.extreme, first.half, first.bars) == (63, 73, 10)
    share, half, extra, drift = snapshots(x)
    assert share[63] == 0 and share[73] == pytest.approx(0.5)
    assert np.isnan(half[72]) and half[73] == 10
    assert extra[63] > 0
    assert np.isnan(drift[:383]).all()
    assert 0 < np.nanmin(drift[6 * 96:]) < 0.6
    # Losing two readings does not add two observations to the recovery timer.
    x[68:70] = np.nan
    assert moves(x)[0].bars == 8


def test_steady_ramp_and_known_pair_counts():
    ramp = np.arange(800, dtype=float)
    values = compute_extra({"TP": ramp, "CP": 10 * ramp}, "TP")
    assert values["B19"][-1] == 100 and values["B20"][-1] == 1
    assert values["B21"][-1] == 0 and values["B22"][50] == 5 and values["B22"][51] == 0.5
    assert values["B23"][-1] == 4 and values["B24"][-1] == 66
    assert values["B26"][-1] == 1 and values["B27"][-1] == 1 and values["B28"][-1] == 0
    assert len(WELL_TAGS) == len(set(WELL_TAGS)) == 22
    for name in ("speed_gap", "snap_back", "macd_histogram", "cusum", "trend_window",
                 "new_extreme", "noise_change", "breadth"):
        assert REGISTRY[name].as_dict()["library"] == "Beta"


@pytest.mark.parametrize("bad", ['snap_back(TP, "bad")', 'trend_window(TP, "bad")',
                                 'cusum(TP, "bad")', "breadth(TP, TP)", "breadth(TP, 4)", "breadth(WELL)"])
def test_extra_arguments_checked(examples, bad):
    with pytest.raises(CalcError):
        evaluate(app.field, f'output("Check", {bad})', 3)


def test_one_big_event_does_not_hide_the_next():
    """The older rule ranks against 30 days, so a hard drop keeps later ones off the top of the list."""
    from db.load import beta_results
    caught = {"new": 0, "old": 0}
    for seed in range(8):
        rng = np.random.default_rng(seed)
        noise, x = rng.normal(0, 1, 4200), np.zeros(4200)
        for i in range(1, len(x)):
            x[i] = 0.94 * x[i - 1] + noise[i]
        fall = -2.0 * np.minimum(np.arange(1, 25), 8) * np.diff(x).std()
        x[3000:3024] += fall      # ten days earlier
        x[3960:3984] += fall
        caught["new"] += (compute_extra({"TP": x}, "TP")["B33"][3960:3984] == 1).any()
        caught["old"] += (beta_results(x)["needs_attention"][3960:3984] == 1).any()
    assert caught["new"] == 8 and caught["old"] < 8

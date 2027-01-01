"""Default tips and all one-stream cards, including nullable conditions and opt-in SQLite results."""
import ast
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import app
from calc.engine import evaluate, plain
from calc.templates import catalog
from db.defaults import build_defaults
from db.load import connect, load

DEFAULT = [t for t in catalog() if t["library"] == "Default"]
SINGLE = [t for t in DEFAULT if t["one_stream"]]


def test_each_default_tip_is_present():
    assert len(DEFAULT) == 200 and len(SINGLE) == 53
    for item in DEFAULT:
        assert set(item["tip"]) == {"high", "low", "misleads", "history"}
        assert all(value.strip() for value in item["tip"].values())
    assert len({t["tip"]["high"] for t in DEFAULT}) > 180


@pytest.fixture(scope="module")
def examples(tmp_path_factory):
    rng = np.random.default_rng(77)
    times = pd.date_range("2026-01-01", periods=260, freq="15min")
    frames = {}
    for well in (3, 11, 24):
        values = 166 + well + rng.normal(0, 8, len(times))
        values[0] = values[35:39] = values[200:218] = np.nan
        values[44:51] = [200, np.nan, 202, 205, 150, 145, 143]
        values[75:107] = 155
        values[117:122] = [140, 140, np.nan, 140, 130]
        values[173:177] = [0, 0, -123.457, 450]
        frames[20000 + well] = pd.DataFrame({"F7": values, "F8": 100 + rng.normal(size=len(times))}, index=times)

    root = tmp_path_factory.mktemp("default_cards")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(app.field, "frame_for", lambda d: frames.get(d["id"]))
        mp.setattr(app, "USERDATA", root)
        mp.setattr(app, "USER", "demo")
        mp.setattr(app, "PASS", "demo")
        mp.setattr(app, "COMPANY", "000")
        mp.setattr(app, "tokens", {})
        mp.setattr(app, "hits", {})
        db = connect(root / "beta.db")
        try:
            load(db, app.field, {"TP", "CP"})
            for well in (3, 11, 24):
                assert build_defaults(db, app.field, well=well) == len(SINGLE) * len(times)
            with TestClient(app.app, base_url="http://127.0.0.1:8001") as web:
                yield frames, db, web
        finally:
            db.close()


@pytest.mark.parametrize("item", SINGLE, ids=lambda item: item["id"])
def test_default_card_examples(examples, item):
    frames, db, web = examples
    card = item["code_card"]
    assert card["formula_id"] == item["id"]
    assert len(card["python"].splitlines()) < 45
    source = ast.parse(card["python"])
    function = next(n.name for n in source.body if isinstance(n, ast.FunctionDef))
    scope = {}
    # Only examples in the repository are executed, never user-entered material.
    exec(card["python"], scope)
    for well in (3, 11, 24):
        x = frames[20000 + well].F7
        result, = evaluate(app.field, item["code"], well).outputs.values()
        edited, = evaluate(app.field, card["sandbox"], well).outputs.values()
        assert result.kind == edited.kind
        np.testing.assert_array_equal(result.data, edited.data)
        got = scope[function](x.copy())
        assert got.index.equals(x.index)
        if result.kind == "bool":
            assert pd.api.types.is_bool_dtype(got.dtype)
            assert [None if pd.isna(v) else bool(v) for v in got] == plain(result)
        else:
            np.testing.assert_allclose(got.to_numpy(float), result.data, rtol=1e-8, atol=1e-8, equal_nan=True)
        with patch("requests.post", side_effect=web.post) as post:
            exec(card["endpoint"].replace('"well": 3', f'"well": {well}'), scope)
        assert post.call_count == 2
        assert scope["reply"]["ok"] and scope["values"] == plain(result)
        stamps = x.index.as_unit("ms").asi8 + 900_000
        params = card["sql_params"] | {"well": well, "start": int(stamps[0]), "end": int(stamps[-1])}
        rows = db.execute(card["sql"], params).fetchall()
        np.testing.assert_array_equal([r[0] for r in rows], stamps)
        np.testing.assert_allclose(np.asarray([r[1] for r in rows], float), x, equal_nan=True)
        np.testing.assert_array_equal([r[2] for r in rows], x.notna().astype(int))
        np.testing.assert_allclose(np.asarray([r[3] for r in rows], float), result.data, equal_nan=True)


def test_repeat_and_switch_stream(examples):
    frames, db, _ = examples
    count = db.execute("SELECT COUNT(*) FROM default_value").fetchone()[0]
    assert db.execute("SELECT row_count FROM table_stats WHERE name='default_value'").fetchone()[0] == count
    build_defaults(db, app.field)
    assert db.execute("SELECT COUNT(*) FROM default_value").fetchone()[0] == count
    build_defaults(db, app.field, well=3, stream="CP")
    rows = db.execute("""SELECT value FROM default_value AS v JOIN tag AS t ON t.tag_id=v.tag_id
                         WHERE v.well=3 AND t.short_name='CP' AND v.formula_id='141' ORDER BY close_ts""")
    np.testing.assert_allclose([r[0] for r in rows], frames[20003].F8.abs())
    for bad in ("WELL", "abs(TP)", "TP;DELETE"):
        with pytest.raises(ValueError):
            build_defaults(db, app.field, stream=bad)
    with patch.object(app.field, "frame_for", lambda d: frames.get(d["id"]) + 1 if d["id"] in frames else None):
        with pytest.raises(ValueError, match="differ"):
            build_defaults(db, app.field)
    total = count + 53 * len(frames[20003])
    assert db.execute("SELECT COUNT(*) FROM default_value").fetchone()[0] == total
    assert db.execute("SELECT row_count FROM table_stats WHERE name='default_value'").fetchone()[0] == total
    # A future reload must remove superseded results for that bar.
    db.execute("SAVEPOINT cleanup")
    try:
        db.execute("""DELETE FROM event_bar WHERE (tag_id, bar_type, close_ts) IN
                      (SELECT tag_id, bar_type, close_ts FROM default_value WHERE well=3 LIMIT 1)""")
        assert db.execute("SELECT COUNT(*) FROM default_value").fetchone()[0] == total - 53
    finally:
        db.execute("ROLLBACK TO cleanup")
        db.execute("RELEASE cleanup")

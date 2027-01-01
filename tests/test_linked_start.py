"""Exercise selection without generating the default sample or touching the user's databases."""
import csv
import json
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import app
import db.load
import start_beta as beta


@pytest.fixture
def root(tmp_path, monkeypatch):
    shutil.copytree(beta.ROOT / "config", tmp_path / "config")
    monkeypatch.setattr(beta, "ROOT", tmp_path)
    monkeypatch.setattr(beta, "ensure_sample", lambda: pytest.fail("Linked mode must not generate a sample"))
    monkeypatch.setattr(app, "tokens", {})
    monkeypatch.setattr(app, "hits", {})
    monkeypatch.setenv("BETA_LIVE_DB", "original-live.db")
    yield tmp_path
    app.load.cache_clear()


def test_default_start_uses_original_preparation(monkeypatch):
    prepared = object()
    monkeypatch.setattr(beta, "prepare", lambda: prepared)
    with beta.history() as module:
        assert module is prepared


def test_missing_or_incomplete_linked_data_stops_before_any_load(root):
    with pytest.raises(RuntimeError, match="gen_linked.py"):
        with beta.history(linked=True):
            pytest.fail("Missing data accepted")
    data = root / "data_linked"
    data.mkdir()
    (data / "10001.csv").touch()
    with pytest.raises(RuntimeError, match="10001.csv"):
        with beta.history(linked=True):
            pytest.fail("Empty CSV accepted")
    assert not (root / "data").exists() and not (root / "userdata_linked").exists()


@pytest.mark.parametrize("name", ["data_linked", "userdata_linked"])
def test_linked_paths_cannot_alias_another_folder(root, name):
    try:
        (root / name).symlink_to(root / "other", target_is_directory=True)
    except OSError:
        pytest.skip("Directory links unavailable")
    with pytest.raises(RuntimeError, match="link or junction"):
        with beta.history(linked=True):
            pytest.fail("Directory link accepted")
    assert not (root / "other").exists()


def test_linked_csv_series_sqlite_and_cache_are_isolated(root, monkeypatch):
    original = app.DATA, app.USERDATA, app.RESULTS
    data, state = root / "data_linked", root / "userdata_linked"
    data.mkdir()
    for device in app.DEVICES:
        fields = app.FIELDS[device["typeCode"]]
        with (data / f"{device['id']}.csv").open("w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["dateTime", *fields])
            for i in range(96):
                stamp = datetime(2026, 6, 1) + timedelta(minutes=i * 15)
                writer.writerow([stamp, *(170 + i if name == "F7" else f["sample"]
                                          for name, f in fields.items())])

    # Keep the real SQL loader, restricting materialization to the tag under test.
    load = db.load.load
    monkeypatch.setattr(db.load, "load", lambda db, field: load(db, field, {"TP"}))
    with beta.history(linked=True) as module:
        assert module.DATA == data and module.USERDATA == state and module.RESULTS == state / "results"
        assert os.environ["BETA_LIVE_DB"] == str(state / "live.db")
        with TestClient(module.app) as client:
            client.params = {"companyId": app.COMPANY}
            token = client.post("/zdapi/auth/login", params={"username": app.USER, "password": app.PASS})
            client.headers["Authorization"] = "Bearer " + token.json()["token"]
            result = client.get("/sandbox/series", params={"well": 3, "tags": "TP"}).json()
            assert result["step"] == 900000 and result["series"]["TP"]["values"] == list(range(170, 266))
            stats = client.post("/sandbox/queries/Q18", json={}).json()["rows"]
            assert next(row["row_count"] for row in stats if row["name"] == "raw_reading") == 25 * 96
            assert client.get("/sandbox/runs").json() == {"runs": []}
            assert client.get("/sandbox/layouts").json() == {"layouts": []}
            assert (state / "workbench.db").is_file()
        with closing(sqlite3.connect(state / "beta.db")) as connection:
            assert connection.execute("SELECT min(value_num),max(value_num) FROM raw_reading").fetchone() == (170, 265)
        assert "data_linked/20003.csv" in json.loads((state / "beta-source.json").read_text())

    assert (app.DATA, app.USERDATA, app.RESULTS) == original and os.environ["BETA_LIVE_DB"] == "original-live.db"
    assert not (root / "data").exists() and not (root / "userdata").exists()
    monkeypatch.setattr(db.load, "load", lambda *_: pytest.fail("Unchanged linked data was reloaded"))
    with beta.history(linked=True):
        pass

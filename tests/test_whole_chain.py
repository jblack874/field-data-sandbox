"""Data generator, server, puller, detector and scorer working together through their real commands."""
import subprocess
import sys
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient

import app as server
import connector.__main__ as puller
import detectors.__main__ as detector
import scoring.__main__ as scorer
from connector.client import ZdScadaClient

ROOT = Path(__file__).resolve().parents[1]
WINDOW = ["--start", "2026-06-01 00:00:00", "--end", "2026-07-20 00:00:00"]


def test_generate_pull_detect_and_score(tmp_path, monkeypatch, capsys):
    subprocess.run([sys.executable, str(ROOT / "gen_data.py"), "--seed", "3"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(server, "DATA", tmp_path / "data")
    monkeypatch.setattr(server, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(server, "MAX_ROWS", 10000)  # makes the puller split its chunks
    web = TestClient(server.app)
    monkeypatch.setattr(puller, "ZdScadaClient", lambda settings: ZdScadaClient(settings, session=web))

    assert puller.main(["pull", "--channel", "sv", *WINDOW]) == 0
    source = pd.read_csv("data/10001.csv")
    stored = pd.read_parquet("store/sv/10001.parquet")
    assert len(stored) == (source.dateTime < "2026-07-20").sum()
    pd.testing.assert_series_equal(stored.F1, source.F1[: len(stored)], check_exact=False)
    assert puller.main(["pull", "--channel", "sv", *WINDOW]) == 0
    assert "chunks_done=0" in capsys.readouterr().out

    assert detector.main(["run", "--method", "baseline", "--run", "baseline"]) == 0
    assert scorer.main(["score", "--run", "baseline", "--random-repeats", "3"]) == 0
    token = web.post("/zdapi/auth/login", params={"username": server.USER, "password": server.PASS, "companyId": "000"}).json()["token"]
    events = web.get("/sandbox/events", params={"run": "baseline", "companyId": "000"}, headers={"Authorization": f"Bearer {token}"})
    assert len(events.json()["events"]) == len(pd.read_csv("results/events_baseline.csv")) > 0

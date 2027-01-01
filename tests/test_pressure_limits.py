"""The starter calculation, Pressure watch, as the page ships it."""
import json
import re
import subprocess
import sys

import pandas as pd
import pytest

import app as server
from calc.data import Field
from calc.engine import evaluate, report
from calc.testbench import attach

PAGE = (server.ROOT / "static/workbench.js").read_text(encoding="utf-8")
STARTER = re.search(r"const STARTER = `(.*?)`;", PAGE, re.S)[1]


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    """The real 7-day sample, made by the real script in a folder of its own."""
    root = tmp_path_factory.mktemp("sample")
    (root / "config").mkdir()
    for name in ("config/tags.json", "config/devices.json", "make_sample.py"):
        (root / name).write_bytes((server.ROOT / name).read_bytes())
    subprocess.run([sys.executable, "make_sample.py"], cwd=root, check=True, capture_output=True)
    frames = {}

    def frame(device):
        if device["id"] not in frames:
            frames[device["id"]] = pd.read_csv(root / f"data/{device['id']}.csv", parse_dates=["dateTime"], index_col="dateTime")
        return frames[device["id"]]
    return attach(Field(json.loads((root / "config/devices.json").read_text()), json.loads((root / "config/tags.json").read_text()), frame))


def test_the_limits_joe_set():
    found = {name: float(value) for name, value in re.findall(r'parameter\("([^"]+)", ([\d.]+)', STARTER)}
    assert found == {"Watch enter": 15, "Watch clear": 10, "Warning enter": 20, "Warning clear": 13, "Critical enter": 25, "Critical clear": 15}


def test_every_well_in_the_sample_reads_normal_once_it_has_history(sample):
    for well in sample.wells():
        spans = report(evaluate(sample, STARTER, well))["states"][0]["intervals"]
        assert [s["state"] for s in spans] == ["UNKNOWN", "NORMAL"], well
        assert (spans[0]["end"] - spans[0]["start"]) / 3_600_000 < 19
        assert not report(evaluate(sample, STARTER, well))["alarms"]


def test_every_state_shows_on_the_test_bench(sample):
    got = report(evaluate(sample, STARTER.replace("DP = TP - CP", "DP = BT_DOUBLE_DOWN"), 1))
    words = [s["state"] for s in got["states"][0]["intervals"]]
    assert words == ["UNKNOWN", "NORMAL", "WATCH", "WARNING", "CRITICAL", "WARNING", "WATCH", "NORMAL"]
    assert len(got["alarms"]) == 1

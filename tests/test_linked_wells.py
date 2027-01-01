"""Score the generated CSVs with the Workbench calculation engine and the open model."""
import json

import numpy as np
import pandas as pd
import pytest

import app
import gen_linked
from calc.data import Field
from calc.engine import evaluate
from calc.partials import fit

MODEL = json.loads(gen_linked.CONFIG.read_text(encoding="utf-8"))
GRID = pd.date_range("2026-06-01", periods=90 * 96, freq="15min")
WARM = 7 * 96 + 4  # full seven days of one-hour moves


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    root = tmp_path_factory.mktemp("linked")
    folder = gen_linked.generate(root)
    assert list(root.iterdir()) == [root / "data_linked"]
    assert {p.name for p in folder.iterdir()} == {f"{d['id']}.csv" for d in app.DEVICES}
    with pytest.raises(FileExistsError):
        gen_linked.generate(root)
    frames = {}
    for d in app.DEVICES:
        frame = pd.read_csv(folder / f"{d['id']}.csv", parse_dates=["dateTime"], index_col="dateTime")
        assert frame.index.equals(GRID)
        assert list(frame.columns) == list(app.FIELDS[d["typeCode"]])
        assert not frame.isna().any().any()
        assert np.isfinite(frame.filter(regex=r"^F").to_numpy()).all()
        frames[d["id"]] = frame
    return Field(app.DEVICES, app.TAGS, lambda device: frames[device["id"]])


def test_replace_refuses_a_redirected_folder(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    try:
        (tmp_path / "data_linked").symlink_to(other, target_is_directory=True)
    except OSError:
        pytest.skip("Directory links unavailable")
    with pytest.raises(ValueError, match="junction"):
        gen_linked.generate(tmp_path, replace=True)
    assert not list(other.iterdir())


def errors(spec, first, second, a, b, share):
    """Reconstruct the two slopes independently at the time of each estimate."""
    days = (GRID - GRID[0]).total_seconds().to_numpy() / 86400
    phase = 2 * np.pi * (days + spec["phase_days"]) / MODEL["drift_days"]
    estimates = []
    for name, measured, wave in [(first, a, np.sin), (second, b, np.cos)]:
        truth = spec[name] * (1 + MODEL["drift_fraction"] * wave(phase))
        relative = np.abs(measured[WARM:] / truth[WARM:] - 1)
        assert np.isfinite(relative).all()
        estimates.append(np.median(relative))
    assert 50 <= np.median(share[WARM:]) <= 90
    return estimates


def test_90_day_partial_recovery(history):
    code = """
output("casing", partial(TP, CP, given=Q))
output("flow", partial(TP, Q, given=CP))
output("pressure share", explained(TP, CP, given=Q))
output("load", partial(AMPS, PEAK, given=SPM))
output("speed", partial(AMPS, SPM, given=PEAK))
output("current share", explained(AMPS, PEAK, given=SPM))
"""
    results = []
    for spec in MODEL["wells"]:
        out = evaluate(history, code, spec["well"]).outputs
        pressure = errors(spec, "tp_per_cp", "tp_per_q", out["casing"].data, out["flow"].data,
                          out["pressure share"].data)
        current = errors(spec, "amps_per_peak", "amps_per_spm", out["load"].data, out["speed"].data,
                         out["current share"].data)
        results.append(pressure + current)
        cp = history.frame_for({"id": 20000 + spec["well"]}).F8
        assert (cp.std() > 6) == bool(spec["slug_hours"])
    passed = np.count_nonzero(np.max(results, axis=1) <= .10)
    print(f"{passed}/25 wells within 10% on all four partials. Worst median errors (%):",
          np.round(100 * np.max(results, axis=0), 2))
    assert passed >= 20


def test_shared_compressor_temperature(history):
    hour = GRID.hour.to_numpy() + GRID.minute.to_numpy() / 60
    daily = np.sin(2 * np.pi * (hour - 9) / 24)
    for spec in MODEL["compressors"]:
        frame = history.frame_for({"id": spec["device"]})
        ratio = (frame.F2.to_numpy() + 14.7) / (frame.F1.to_numpy() + 14.7)
        slopes = fit(frame.F3.to_numpy(), ratio, daily, 7 * 96, 4)
        assert max(errors(spec, "dt_per_ratio", "dt_per_day_wave", *slopes)) <= .10


def test_open_fault_shows_up_in_leftover_only(history):
    fault = MODEL["fault"]
    start = GRID.get_loc(pd.Timestamp(fault["start"]))
    assert fault["hours"] == 12
    at = slice(start, start + 48)
    source = """
output("pressure", TP)
output("raw", distance(TP, "7d"))
output("residual", distance(leftover(TP, CP, given=Q), "7d"))
"""
    out = evaluate(history, source, fault["well"]).outputs
    tp = out["pressure"].data
    low, high = np.percentile(tp[start - 7 * 96:start], [5, 95])
    assert low <= tp[at].min() <= tp[at].max() <= high
    assert np.max(np.abs(out["raw"].data[at])) < 3
    residual = out["residual"].data
    assert np.count_nonzero(residual[at] <= -3) >= 44
    assert np.max(np.abs(residual[start - 48:start])) < 3
    assert np.max(np.abs(residual[start + 52:start + 100])) < 3
    hits = np.count_nonzero(np.abs(residual[at]) >= 3)
    print(f"Fault bars at |Distance| >= 3. Raw 0/48, leftover {hits}/48")


def test_turning_off_fault_changes_only_the_disclosed_48_readings(history):
    fault = MODEL["fault"]
    clean = dict(MODEL, fault=dict(fault, tp_offset_psi=0))
    start = GRID.get_loc(pd.Timestamp(fault["start"]))
    for device, fields in gen_linked.readings(clean):
        frame = history.frame_for({"id": device})
        for column, values in fields.items():
            if column.startswith("F"):
                expected = np.zeros(len(GRID))
                if device == 20000 + fault["well"] and column == "F7":
                    expected[start:start + 48] = fault["tp_offset_psi"]
                # Numeric fields are rounded to three decimal places on disk.
                np.testing.assert_allclose(frame[column].to_numpy() - values, expected, atol=.000501)

"""Tests for Lane 4 baseline detector and external engine adapter."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from detectors.base import EVENT_COLUMNS, validate_events_dataframe
from detectors.baseline import BaselineDetector
from detectors.engine_adapter import check_job_output, run_external_engine


def _noisy(df: pd.DataFrame, frac: float = 0.004) -> pd.DataFrame:
    """Real sensors never repeat exactly, so give every number a little scatter."""
    rng = np.random.default_rng(7)
    held = df["F5"].copy() if df["S1"].iloc[0] == "FLOWING" else None
    for col in [c for c in df.columns if c.startswith("F")]:
        df[col] = df[col] * (1 + rng.normal(0, frac, len(df)))
    if held is not None:
        df["F4"] = 3.0 * np.sqrt(df["F1"] * df["F2"])
        df["F5"] = held
    return df


def _make_times(n_days: int = 35, start: str = "2026-06-01 00:00:00") -> pd.DatetimeIndex:
    return pd.date_range(start=start, periods=n_days * 96, freq="15min")


def _clean_meter(idx: pd.DatetimeIndex, c_val: float = 3.0) -> pd.DataFrame:
    n = len(idx)
    hours = idx.hour.to_numpy()
    cycle = np.sin(2.0 * np.pi * (hours - 9.0) / 24.0)
    f1 = 45.0 + 0.5 * cycle
    f2 = 145.0 + 1.0 * cycle
    f3 = 75.0 + 6.0 * cycle
    f4 = c_val * np.sqrt(f1 * f2)
    return pd.DataFrame(
        {
            "time": idx,
            "F1": f1,
            "F2": f2,
            "F3": f3,
            "F4": f4,
            "F5": np.full(n, 310.0),
            "F6": np.full(n, 12.7),
            "S1": ["FLOWING"] * n,
            "B1": pd.Series([False] * n, dtype="boolean"),
        }
    ).set_index("time")


def _clean_poc(idx: pd.DatetimeIndex) -> pd.DataFrame:
    n = len(idx)
    return pd.DataFrame(
        {
            "time": idx,
            "F1": np.full(n, 7.5),
            "F2": np.full(n, 84.0),
            "F3": np.full(n, 24500.0),
            "F4": np.full(n, 9800.0),
            "F5": np.full(n, 86.0),
            "F6": np.full(n, 38.0),
            "F7": np.full(n, 185.0),
            "F8": np.full(n, 95.0),
            "S1": ["PUMPING"] * n,
            "S2": ["AUTO"] * n,
            "B1": pd.Series([False] * n, dtype="boolean"),
        }
    ).set_index("time")


def _clean_cmp(idx: pd.DatetimeIndex) -> pd.DataFrame:
    n = len(idx)
    hours = idx.hour.to_numpy()
    cycle = np.sin(2.0 * np.pi * (hours - 9.0) / 24.0)
    return pd.DataFrame(
        {
            "time": idx,
            "F1": np.full(n, 62.0),
            "F2": np.full(n, 940.0),
            "F3": 265.0 + 6.0 * cycle,
            "F4": np.full(n, 1180.0),
            "F5": np.full(n, 58.0),
            "F6": 178.0 + 6.0 * cycle,
            "F7": 182.0 + 6.0 * cycle,
            "F8": np.full(n, 0.35),
            "S1": ["RUNNING"] * n,
            "S2": ["NONE"] * n,
            "B1": pd.Series([False] * n, dtype="boolean"),
        }
    ).set_index("time")


def _devices_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"deviceId": 10001, "name": "MTR-1", "typeCode": "MTR", "well": 1, "compressorId": 30001},
            {"deviceId": 20001, "name": "POC-1", "typeCode": "POC", "well": 1, "compressorId": 30001},
            {"deviceId": 30001, "name": "CMP-1", "typeCode": "CMP", "well": None, "compressorId": None},
        ]
    )


def test_clean_device_and_diurnal_cycle_no_alerts() -> None:
    idx = _make_times(40)
    frames = {
        10001: _noisy(_clean_meter(idx)),
        20001: _noisy(_clean_poc(idx)),
        30001: _noisy(_clean_cmp(idx)),
    }
    devs = _devices_df()
    det = BaselineDetector()
    det.fit(frames, devs)
    events = det.detect(frames, devs)
    assert events == []


def test_frozen_sensor_is_data_problem_not_fault() -> None:
    idx = _make_times(40)
    m = _noisy(_clean_meter(idx))
    test_start = idx.get_loc(pd.Timestamp("2026-07-01 00:00:00"))
    m.iloc[test_start : test_start + 24, m.columns.get_loc("F1")] = 51.234
    m.iloc[test_start : test_start + 24, m.columns.get_loc("F4")] = 333.444
    frames = {10001: m}
    devs = pd.DataFrame([{"deviceId": 10001, "name": "MTR-1", "typeCode": "MTR", "well": 1, "compressorId": None}])

    det = BaselineDetector()
    det.fit(frames, devs)
    events = det.detect(frames, devs)
    assert any(e.kind == "DATA_PROBLEM" and e.type == "FROZEN_VALUE" for e in events)
    assert not any(e.kind == "FAULT" for e in events)


def test_compressor_trip_suppresses_well_rate_loss_faults() -> None:
    idx = _make_times(40)
    m = _noisy(_clean_meter(idx))
    cmp_df = _noisy(_clean_cmp(idx))
    s = idx.get_loc(pd.Timestamp("2026-07-05 00:00:00"))
    e = s + 48

    cmp_df.iloc[s:e, cmp_df.columns.get_loc("S1")] = "DOWN"
    cmp_df.iloc[s:e, cmp_df.columns.get_loc("S2")] = "ESD_TRIP"
    cmp_df.iloc[s:e, cmp_df.columns.get_loc("F4")] = 0.0
    cmp_df.iloc[s:e, cmp_df.columns.get_loc("B1")] = True

    m.iloc[s:e, m.columns.get_loc("F1")] = 15.0
    m.iloc[s:e, m.columns.get_loc("F4")] = 40.0

    frames = {10001: m, 30001: cmp_df}
    devs = _devices_df()
    det = BaselineDetector()
    det.fit(frames, devs)
    events = det.detect(frames, devs)

    cmp_trips = [ev for ev in events if ev.deviceId == 30001 and ev.type == "COMPRESSOR_TRIP"]
    assert len(cmp_trips) == 1
    meter_faults = [ev for ev in events if ev.deviceId == 10001 and ev.kind == "FAULT"]
    assert meter_faults == []


def test_no_peeking_cutoff_invariance() -> None:
    idx = _make_times(45)
    poc = _noisy(_clean_poc(idx))
    s = idx.get_loc(pd.Timestamp("2026-07-02 00:00:00"))
    poc.iloc[s : s + 30, poc.columns.get_loc("F3")] = 4000.0
    poc.iloc[s : s + 30, poc.columns.get_loc("F4")] = 1200.0
    poc.iloc[s : s + 30, poc.columns.get_loc("B1")] = True

    devs = pd.DataFrame([{"deviceId": 20001, "name": "POC-1", "typeCode": "POC", "well": 1, "compressorId": None}])
    det_full = BaselineDetector()
    det_full.fit({20001: poc}, devs)
    full_events = det_full.detect({20001: poc}, devs)

    cutoff_ts = pd.Timestamp("2026-07-02 04:00:00")
    poc_cut = poc[poc.index <= cutoff_ts]
    det_cut = BaselineDetector()
    det_cut.fit({20001: poc_cut}, devs)
    cut_events = det_cut.detect({20001: poc_cut}, devs)

    cut_before = [e for e in cut_events if pd.Timestamp(e.detectedAt) < cutoff_ts]
    full_map = {(e.deviceId, e.type, e.startTime, e.detectedAt): e for e in full_events}
    for e in cut_before:
        key = (e.deviceId, e.type, e.startTime, e.detectedAt)
        assert key in full_map


def test_engine_adapter_roundtrip(tmp_path: Path) -> None:
    idx = _make_times(35)
    frames = {10001: _noisy(_clean_meter(idx))}
    devs = pd.DataFrame([{"deviceId": 10001, "name": "MTR-1", "typeCode": "MTR", "well": 1, "compressorId": None}])
    results_dir = tmp_path / "results"
    example_script = Path(__file__).resolve().parents[1] / "example_engine.py"
    cmd = f'"{sys.executable}" "{example_script}"'

    out_csv = run_external_engine("engine1", frames, devs, results_dir, engine_cmd=cmd)
    assert out_csv.exists()
    df = pd.read_csv(out_csv, dtype=str, keep_default_na=False)
    assert list(df.columns) == EVENT_COLUMNS
    assert validate_events_dataframe(df) == []
    checked = check_job_output("engine1", results_dir)
    assert checked.exists()
    _ = os.environ


def _run(frames: dict[int, pd.DataFrame], devs: pd.DataFrame | None = None):
    devs = _devices_df() if devs is None else devs
    det = BaselineDetector()
    det.fit(frames, devs)
    return det.detect(frames, devs)


def _at(idx: pd.DatetimeIndex, when: str) -> int:
    return idx.get_loc(pd.Timestamp(when))


def _case(kind: str):
    """One clear, hand-made example of each equipment fault the baseline claims to find."""
    idx = _make_times(40)
    m, p, c = _noisy(_clean_meter(idx)), _noisy(_clean_poc(idx)), _noisy(_clean_cmp(idx))
    s = _at(idx, "2026-07-03 00:00:00")
    w = slice(s, s + 48)

    def scale(df, col, k):
        df.iloc[w, df.columns.get_loc(col)] *= k

    dev = 20001
    if kind in ("STUCK_VALVE", "METER_FREEZE", "LIQUID_LOADING"):
        dev, k = 10001, {"STUCK_VALVE": 0.3, "METER_FREEZE": 0.05}.get(kind)
        if k is None:
            k = 0.5 + 0.2 * np.sin(np.arange(48) * 1.7)
        scale(m, "F1", k)
        scale(m, "F4", np.sqrt(k))
    elif kind == "GAS_INTERFERENCE":
        scale(p, "F5", 0.5)
    elif kind == "PUMP_WEAR":
        scale(p, "F5", 0.5)
        scale(p, "F2", 1.12)
    elif kind == "TUBING_LEAK":
        scale(p, "F7", 0.7)
        scale(p, "F3", 0.85)
    elif kind == "PARTED_RODS":
        scale(p, "F3", 0.3)
        scale(p, "F4", 0.4)
    elif kind == "MOTOR_OVERLOAD":
        scale(p, "F6", 1.5)
    else:
        dev = 30001
        if kind == "BEARING_WEAR":
            scale(c, "F8", 2.0)
        elif kind == "OIL_PRESSURE_LOSS":
            scale(c, "F5", 0.6)
        else:
            for col in ("F3", "F6", "F7"):
                scale(c, col, 1.2)
    return {10001: m, 20001: p, 30001: c}, dev


@pytest.mark.parametrize("kind", [
    "STUCK_VALVE", "METER_FREEZE", "LIQUID_LOADING", "GAS_INTERFERENCE", "PUMP_WEAR", "TUBING_LEAK",
    "PARTED_RODS", "MOTOR_OVERLOAD", "BEARING_WEAR", "OIL_PRESSURE_LOSS", "COOLING_FAULT",
])
def test_each_claimed_fault_is_found(kind: str) -> None:
    frames, dev = _case(kind)
    events = _run(frames)
    assert any(e.deviceId == dev and e.type == kind for e in events)
    assert all(e.deviceId == dev for e in events)


def test_blank_gap_and_spike_are_data_problems() -> None:
    idx = _make_times(40)
    m = _noisy(_clean_meter(idx))
    a, b = _at(idx, "2026-07-02 00:00:00"), _at(idx, "2026-07-05 00:00:00")
    m.iloc[a : a + 8, m.columns.get_loc("F2")] = np.nan
    m.iloc[b, m.columns.get_loc("F1")] *= 2.5
    m = m.drop(m.index[b + 200 : b + 212])
    events = _run({10001: m})
    assert [e.type for e in events].count("DROPOUT") == 2
    assert any(e.type == "SPIKE" for e in events)
    assert not any(e.kind == "FAULT" for e in events)


def test_slow_drift_of_one_sensor() -> None:
    idx = _make_times(60)
    c = _noisy(_clean_cmp(idx))
    s = _at(idx, "2026-07-01 00:00:00")
    c.iloc[s:, c.columns.get_loc("F2")] *= np.linspace(1, 1.25, len(c) - s)
    events = _run({30001: c})
    assert [(e.type, e.fields) for e in events] == [("SENSOR_DRIFT", "F2")]


def test_no_peeking_with_every_problem_type() -> None:
    frames, _ = _case("LIQUID_LOADING")
    p = _case("GAS_INTERFERENCE")[0][20001]
    c = _case("BEARING_WEAR")[0][30001]
    s = _at(p.index, "2026-07-06 00:00:00")
    p.iloc[s : s + 40, p.columns.get_loc("F7")] = 171.5
    c.iloc[s, c.columns.get_loc("F2")] *= 1.8
    frames = {10001: frames[10001], 20001: p, 30001: c}
    key = lambda e: (e.deviceId, e.type, e.startTime, e.detectedAt)
    full = {key(e) for e in _run(frames)}
    assert len(full) >= 5
    for when in ("2026-07-03 03:00", "2026-07-03 09:00", "2026-07-06 00:00", "2026-07-06 04:00", "2026-07-08 12:00"):
        t = pd.Timestamp(when)
        cut = {key(e) for e in _run({k: v[v.index <= t] for k, v in frames.items()})}
        assert {k for k in cut if pd.Timestamp(k[3]) < t} == {k for k in full if pd.Timestamp(k[3]) < t}

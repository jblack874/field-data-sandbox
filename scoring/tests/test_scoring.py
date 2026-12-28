"""Tests for Lane 5 scorer using hand-worked cases."""

from __future__ import annotations

import random
import time
from itertools import permutations
from pathlib import Path

import pandas as pd
import pytest

from scoring.__main__ import main
from scoring.aliases import normalize_type_code
from scoring.matcher import MatchConfig, best_assignment, match_events
from scoring.metrics import compare_runs, score_run
from scoring.report import append_score_log, write_score_outputs


def _key_df(rows: list[list]) -> pd.DataFrame:
    return pd.DataFrame(
        rows,
        columns=[
            "eventId",
            "deviceId",
            "kind",
            "type",
            "startTime",
            "endTime",
            "severity",
            "fieldsAffected",
            "causedByEventId",
        ],
    )


def _events_df(rows: list[list]) -> pd.DataFrame:
    return pd.DataFrame(
        rows,
        columns=[
            "eventId",
            "deviceId",
            "kind",
            "type",
            "startTime",
            "endTime",
            "detectedAt",
            "score",
            "fields",
            "reason",
        ],
    )


def test_perfect_detector_hand_worked() -> None:
    # Hand-worked: 2 test faults, both matched -> R=1.0, P=1.0, F1=1.0.
    key = _key_df(
        [
            ["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", 3, "F1;F4", ""],
            ["K2", 20001, "FAULT", "PUMP_WEAR", "2026-07-05 00:00:00", "2026-07-05 06:00:00", 4, "F5;F2", ""],
        ]
    )
    ev = _events_df(
        [
            ["D1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:30:00", "2026-07-01 06:00:00", "2026-07-01 01:00:00", 0.9, "F1", "ok"],
            ["D2", 20001, "FAULT", "PUMP_WEAR", "2026-07-05 00:30:00", "2026-07-05 06:00:00", "2026-07-05 01:00:00", 0.9, "F5", "ok"],
        ]
    )
    rep = score_run(ev, key, random_repeats=5)
    assert rep["faults"]["tp"] == 2
    assert rep["faults"]["fp"] == 0
    assert rep["faults"]["fn"] == 0
    assert rep["faults"]["recall"] == 1.0
    assert rep["faults"]["precision"] == 1.0
    assert rep["naming"]["named_correctly"] == 2


def test_empty_detector_hand_worked() -> None:
    # Hand-worked: 1 fault, 0 alerts -> R=0.0, P=0.0, FN=1.
    key = _key_df(
        [["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", 3, "F1", ""]]
    )
    ev = _events_df([])
    rep = score_run(ev, key, random_repeats=5)
    assert rep["faults"]["tp"] == 0
    assert rep["faults"]["fn"] == 1
    assert rep["faults"]["recall"] == 0.0


def test_always_on_detector_hand_worked() -> None:
    # Hand-worked: 1 fault, 3 false alarms on other devices -> TP=1, FP=3, R=1.0, P=0.25.
    key = _key_df(
        [["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", 3, "F1", ""]]
    )
    ev = _events_df(
        [
            ["D1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", "2026-07-01 01:00:00", 0.9, "F1", "a"],
            ["D2", 10002, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", "2026-07-01 01:00:00", 0.9, "F1", "b"],
            ["D3", 10003, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", "2026-07-01 01:00:00", 0.9, "F1", "c"],
            ["D4", 10004, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", "2026-07-01 01:00:00", 0.9, "F1", "d"],
        ]
    )
    rep = score_run(ev, key, random_repeats=5)
    assert rep["faults"]["tp"] == 1
    assert rep["faults"]["fp"] == 3
    assert rep["faults"]["precision"] == 0.25


def test_one_long_alert_covers_two_faults_one_to_one() -> None:
    # Hand-worked: 2 faults on device 10001, 1 alert covering both -> TP=1, FN=1, FP=0 (one-to-one).
    key = _key_df(
        [
            ["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 02:00:00", 3, "F1", ""],
            ["K2", 10001, "FAULT", "METER_FREEZE", "2026-07-01 04:00:00", "2026-07-01 06:00:00", 3, "F4", ""],
        ]
    )
    ev = _events_df(
        [
            ["D1", 10001, "FAULT", "UNKNOWN", "2026-07-01 00:00:00", "2026-07-01 07:00:00", "2026-07-01 05:00:00", 0.5, "F1", "long"],
        ]
    )
    rep = score_run(ev, key, random_repeats=5)
    assert rep["faults"]["tp"] == 1
    assert rep["faults"]["fn"] == 1
    assert rep["faults"]["fp"] == 0
    assert rep["naming"]["named_correctly"] == 0  # UNKNOWN cannot count as correctly named


def test_two_alerts_on_one_fault_duplicate() -> None:
    # Hand-worked: 1 fault, 2 alerts on it -> TP=1, duplicates=1, FP=0.
    key = _key_df(
        [["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", 3, "F1", ""]]
    )
    ev = _events_df(
        [
            ["D1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:15:00", "2026-07-01 02:00:00", "2026-07-01 00:30:00", 0.8, "F1", "a"],
            ["D2", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 02:15:00", "2026-07-01 05:00:00", "2026-07-01 02:30:00", 0.8, "F1", "b"],
        ]
    )
    rep = score_run(ev, key, random_repeats=5)
    assert rep["faults"]["tp"] == 1
    assert rep["counts"]["duplicates"] == 1
    assert rep["faults"]["fp"] == 0


def test_grace_window_inside_and_outside_24h() -> None:
    # Hand-worked: key ends 2026-07-01 06:00:00; +24h is 2026-07-02 06:00:00.
    # D_in at 2026-07-02 05:00 matches K1; D_out at 2026-07-03 12:00 is FP.
    key = _key_df(
        [["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", 3, "F1", ""]]
    )
    ev = _events_df(
        [
            ["D_IN", 10001, "FAULT", "STUCK_VALVE", "2026-07-02 04:00:00", "2026-07-02 05:00:00", "2026-07-02 05:00:00", 0.8, "F1", "inside"],
            ["D_OUT", 10001, "FAULT", "STUCK_VALVE", "2026-07-03 10:00:00", "2026-07-03 12:00:00", "2026-07-03 12:00:00", 0.8, "F1", "outside"],
        ]
    )
    mr = match_events(ev, key, MatchConfig(grace_hours=24.0))
    assert mr.matched_key_to_det == {"K1": "D_IN"}
    assert len(mr.false_alarm_alerts) == 1
    assert mr.false_alarm_alerts[0]["det_event_id"] == "D_OUT"


def test_alert_before_fault_begins_is_not_matched() -> None:
    key = _key_df(
        [["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-02 00:00:00", "2026-07-02 06:00:00", 3, "F1", ""]]
    )
    ev = _events_df(
        [["D1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 02:00:00", "2026-07-01 01:00:00", 0.8, "F1", "early"]]
    )
    mr = match_events(ev, key)
    assert mr.matched_key_to_det == {}
    assert len(mr.false_alarm_alerts) == 1


def test_knockon_and_decoy_alerts() -> None:
    key = _key_df(
        [
            ["K_TRIP", 30001, "FAULT", "COMPRESSOR_TRIP", "2026-07-01 00:00:00", "2026-07-01 06:00:00", 5, "S1", ""],
            ["K_KO", 10001, "FAULT", "COMPRESSOR_TRIP", "2026-07-01 00:00:00", "2026-07-01 06:00:00", 4, "F4", "K_TRIP"],
            ["K_DEC", 10002, "DECOY", "PLANNED_SHUTIN", "2026-07-02 00:00:00", "2026-07-02 06:00:00", 2, "S1", ""],
        ]
    )
    ev = _events_df(
        [
            ["D_KO", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 01:00:00", "2026-07-01 02:00:00", "2026-07-01 02:00:00", 0.6, "F4", "ko"],
            ["D_DEC", 10002, "FAULT", "STUCK_VALVE", "2026-07-02 01:00:00", "2026-07-02 02:00:00", "2026-07-02 02:00:00", 0.6, "F1", "dec"],
        ]
    )
    rep = score_run(ev, key, random_repeats=5)
    assert rep["counts"]["knockon_alerts"] == 1
    assert rep["counts"]["fooled_by_decoy"] == 1
    assert rep["faults"]["fp"] == 1


def test_shuffled_input_order_invariance() -> None:
    key = _key_df(
        [
            ["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", 3, "F1", ""],
            ["K2", 10002, "FAULT", "PUMP_WEAR", "2026-07-02 00:00:00", "2026-07-02 06:00:00", 3, "F5", ""],
        ]
    )
    ev1 = _events_df(
        [
            ["D1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:10:00", "2026-07-01 02:00:00", "2026-07-01 00:30:00", 0.8, "F1", "a"],
            ["D2", 10002, "FAULT", "PUMP_WEAR", "2026-07-02 00:10:00", "2026-07-02 02:00:00", "2026-07-02 00:30:00", 0.8, "F5", "b"],
        ]
    )
    ev2 = ev1.iloc[::-1].reset_index(drop=True)
    r1 = score_run(ev1, key, random_repeats=5)
    r2 = score_run(ev2, key, random_repeats=5)
    assert r1["faults"] == r2["faults"]
    assert r1["naming"]["named_correctly"] == r2["naming"]["named_correctly"]


def test_non_greedy_matching_beats_greedy() -> None:
    # Hand-worked with no grace: K1 (0-10h) overlaps D1 by 2h and D2 by 1h. K2 (0-2h) overlaps only D1, by 2h.
    # Greedy could pair K1 with D1 and leave K2 with nothing (1 match).
    # The best assignment pairs K1 with D2 and K2 with D1 (2 matches).
    key = _key_df(
        [
            ["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 10:00:00", 3, "F1", ""],
            ["K2", 10001, "FAULT", "METER_FREEZE", "2026-07-01 00:00:00", "2026-07-01 02:00:00", 3, "F4", ""],
        ]
    )
    ev = _events_df(
        [
            ["D1", 10001, "FAULT", "METER_FREEZE", "2026-07-01 00:00:00", "2026-07-01 02:00:00", "2026-07-01 01:00:00", 0.8, "F4", "d1"],
            ["D2", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 09:00:00", "2026-07-01 10:00:00", "2026-07-01 09:30:00", 0.8, "F1", "d2"],
        ]
    )
    # With 24h grace every pairing is allowed, so real overlap decides: 1h + 2h beats 2h + 0h.
    assert match_events(ev, key).matched_key_to_det == {"K1": "D2", "K2": "D1"}
    mr = match_events(ev, key, MatchConfig(grace_hours=0))
    assert len(mr.matched_key_to_det) == 2
    assert mr.matched_key_to_det == {"K1": "D2", "K2": "D1"}


def test_clipping_and_unmapped_type_error() -> None:
    key = _key_df(
        [
            ["K_PRE", 10001, "FAULT", "STUCK_VALVE", "2026-06-05 00:00:00", "2026-06-06 00:00:00", 3, "F1", ""],
            ["K_CLIP", 10001, "FAULT", "STUCK_VALVE", "2026-06-20 00:00:00", "2026-06-24 00:00:00", 3, "F1", ""],
        ]
    )
    ev = _events_df([])
    rep = score_run(ev, key, random_repeats=5)
    assert rep["window"]["clipped_key_events"] == 1
    assert rep["window"]["excluded_before_window"] == 1

    bad_key = _key_df(
        [["K_BAD", 10001, "FAULT", "TOTALLY_MADE_UP_FAULT", "2026-07-01 00:00:00", "2026-07-01 06:00:00", 3, "F1", ""]]
    )
    with pytest.raises(ValueError, match="Unmapped event type codes"):
        score_run(ev, bad_key, random_repeats=5)


def test_compare_and_reveal_and_log(tmp_path: Path) -> None:
    key = _key_df(
        [
            ["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", 3, "F1", ""],
            ["K2", 10002, "FAULT", "PUMP_WEAR", "2026-07-02 00:00:00", "2026-07-02 06:00:00", 3, "F5", ""],
        ]
    )
    ev_a = _events_df(
        [["D1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:10:00", "2026-07-01 02:00:00", "2026-07-01 00:30:00", 0.8, "F1", "a"]]
    )
    ev_b = _events_df(
        [["D2", 10002, "FAULT", "PUMP_WEAR", "2026-07-02 00:10:00", "2026-07-02 02:00:00", "2026-07-02 00:30:00", 0.8, "F5", "b"]]
    )
    comp = compare_runs("a", ev_a, "b", ev_b, key)
    assert comp["both"] == 0
    assert comp["only_first"] == 1
    assert comp["only_second"] == 1
    assert comp["neither"] == 0
    assert comp["verdict"] == "no clear difference"

    rep = score_run(ev_a, key, random_repeats=5)
    _, _, reveal_dir = write_score_outputs("a", rep, tmp_path, reveal=True)
    assert reveal_dir is not None
    assert (reveal_dir / "missed_faults.csv").exists()

    ev_path = tmp_path / "events_a.csv"
    key_path = tmp_path / "key.csv"
    ev_a.to_csv(ev_path, index=False)
    key.to_csv(key_path, index=False)
    log_info = append_score_log(tmp_path / "score_log.csv", "a", ev_path, key_path, revealed=True)
    assert log_info["key_uses_count"] == 1


def test_alias_normalization() -> None:
    assert normalize_type_code("gas interference", "FAULT") == "GAS_INTERFERENCE"
    assert normalize_type_code("planned shut-in", "DECOY") == "PLANNED_SHUTIN"


def _alert(eid: str, dev: int, kind: str, etype: str, start: str, end: str, det: str, score: float = 0.5) -> list:
    return [eid, dev, kind, etype, start, end, det, score, "F1", "r"]


def test_assignment_matches_brute_force() -> None:
    rng = random.Random(3)
    for _ in range(300):
        rows, cols = rng.randint(1, 5), rng.randint(1, 5)
        grid = [[rng.choice([0, 0, 1, 2, 5, 9, 10**15]) for _ in range(cols)] for _ in range(rows)]
        wide = grid if rows <= cols else [list(c) for c in zip(*grid)]
        best = max(sum(wide[i][j] for i, j in enumerate(p)) for p in permutations(range(len(wide[0])), len(wide)))
        pairs = best_assignment(grid)
        assert sum(grid[r][c] for r, c in pairs) == best
        assert len({r for r, _ in pairs}) == len({c for _, c in pairs}) == len(pairs)


def test_many_alerts_on_one_device_is_fast() -> None:
    days = pd.date_range("2026-07-01", periods=40, freq="D").strftime("%Y-%m-%d")
    key = _key_df([[f"K{i}", 10001, "FAULT", "STUCK_VALVE", f"{d} 00:00:00", f"{d} 20:00:00", 3, "F1", ""] for i, d in enumerate(days)])
    ev = _events_df([_alert(f"D{i}", 10001, "FAULT", "STUCK_VALVE", f"{d} 01:00:00", f"{d} 19:00:00", f"{d} 02:00:00") for i, d in enumerate(days)])
    began = time.time()
    assert len(match_events(ev, key).matched_key_to_det) == 40
    assert time.time() - began < 5


def test_kind_mixup_is_not_a_duplicate() -> None:
    # One fault. D1 finds it, D2 is an extra fault alert (duplicate), D3 calls it a data problem (mix-up, 1 false alarm).
    key = _key_df([["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", 3, "F1", ""]])
    ev = _events_df([
        _alert("D1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 05:00:00", "2026-07-01 01:00:00"),
        _alert("D2", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 05:30:00", "2026-07-01 06:00:00", "2026-07-01 05:45:00"),
        _alert("D3", 10001, "DATA_PROBLEM", "FROZEN_VALUE", "2026-07-01 01:00:00", "2026-07-01 02:00:00", "2026-07-01 02:00:00"),
    ])
    rep = score_run(ev, key, random_repeats=5)
    assert (rep["counts"]["duplicates"], rep["counts"]["kind_mixups"]) == (1, 1)
    assert (rep["faults"]["tp"], rep["faults"]["fp"], rep["data_problems"]["fp"]) == (1, 0, 1)


def test_delay_and_alarm_time_worked_by_hand() -> None:
    # Fault lasts 10 h and is caught after 2 h: delay 120 min, 20% of its length.
    # Two alerts overlap from hour 1 to 5 and 3 to 7, so 6 h in alarm out of 53 devices x 69 days x 24 h.
    key = _key_df([["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 10:00:00", 3, "F1", ""]])
    ev = _events_df([
        _alert("D1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 01:00:00", "2026-07-01 05:00:00", "2026-07-01 02:00:00"),
        _alert("D2", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 03:00:00", "2026-07-01 07:00:00", "2026-07-01 04:00:00"),
    ])
    rep = score_run(ev, key, random_repeats=5)
    assert rep["delay"]["median_minutes"] == 120.0 and rep["delay"]["median_share_of_length"] == 0.2
    assert rep["rates"]["pct_device_time_in_alarm"] == round(100 * 6 / (53 * 69 * 24), 4)


def test_always_on_baseline_is_really_scored() -> None:
    # One fault from noon to 13:00. An alert a day on 53 devices for 69 days is 3657 alerts. One hits.
    # The next day's alert falls inside the 24 h grace too, so it is a duplicate. The other 3655 are false.
    key = _key_df([["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 12:00:00", "2026-07-01 13:00:00", 3, "F1", ""]])
    on = score_run(_events_df([]), key, random_repeats=5)["baselines"]["always_on"]
    assert (on["alerts"], on["tp"], on["fp"]) == (3657, 1, 3656)


def test_cutoff_is_matched_again() -> None:
    # Two alerts on one fault. The matched one scores 0.5; above 0.8 only the duplicate is left, and it takes over.
    key = _key_df([["K1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 10:00:00", 3, "F1", ""]])
    ev = _events_df([
        _alert("D1", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 09:00:00", "2026-07-01 01:00:00", 0.5),
        _alert("D2", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 09:00:00", "2026-07-01 10:00:00", "2026-07-01 09:30:00", 0.9),
    ])
    sweep = {r["cutoff"]: r for r in score_run(ev, key, random_repeats=5)["cutoff_sweep"]}
    assert (sweep[0.0]["tp"], sweep[0.8]["tp"], sweep[0.8]["fn"]) == (1, 1, 0)


def test_command_line_hides_details_until_reveal(tmp_path: Path) -> None:
    key = _key_df([["SECRET-KEY", 10001, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", 3, "F1", ""]])
    ev = _events_df([_alert("D1", 10002, "FAULT", "STUCK_VALVE", "2026-07-01 00:00:00", "2026-07-01 06:00:00", "2026-07-01 01:00:00")])
    key.to_csv(tmp_path / "key.csv", index=False)
    for run in ("a", "b"):
        ev.to_csv(tmp_path / f"events_{run}.csv", index=False)
    where = ["--results-dir", str(tmp_path), "--key-path", str(tmp_path / "key.csv")]
    assert main(["score", "--run", "a", "--random-repeats", "3", *where]) == 0
    assert not (tmp_path / "reveal_a").exists()
    for name in ("score_a.json", "score_a.md"):
        assert "SECRET-KEY" not in (tmp_path / name).read_text(encoding="utf-8")
    assert main(["score", "--run", "a", "--reveal", "--random-repeats", "3", *where]) == 0
    assert "SECRET-KEY" in (tmp_path / "reveal_a" / "missed_faults.csv").read_text(encoding="utf-8")
    assert main(["compare", "--runs", "a,b", *where]) == 0
    log = pd.read_csv(tmp_path / "score_log.csv")
    assert log["revealed"].tolist() == [False, True, False, False]

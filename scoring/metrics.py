"""Metrics, confidence intervals, baselines, sweeps, and paired comparisons."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from scoring.aliases import load_aliases, normalize_type_code, validate_type_codes
from scoring.matcher import FMT, MatchConfig, MatchResult, match_events

CI_METHOD_NAME = "Wilson score interval (95%)"


def wilson_ci(successes: int, total: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Compute Wilson 95% confidence interval for a binomial proportion."""
    if total <= 0:
        return (0.0, 0.0)
    p = successes / total
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)) / denom
    return (max(0.0, center - margin), min(1.0, center + margin))


def _prf_with_ci(tp: int, fp: int, fn: int) -> dict[str, Any]:
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    r_lo, r_hi = wilson_ci(tp, tp + fn)
    p_lo, p_hi = wilson_ci(tp, tp + fp)
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "support": tp + fn,
        "predicted": tp + fp,
        "recall": round(recall, 4),
        "recall_ci95": [round(r_lo, 4), round(r_hi, 4)],
        "precision": round(precision, 4),
        "precision_ci95": [round(p_lo, 4), round(p_hi, 4)],
        "f1": round(f1, 4),
        "ci_method": CI_METHOD_NAME,
    }


def _infer_device_type(dev_id: int) -> str:
    if 10001 <= dev_id <= 10025:
        return "MTR"
    if 20001 <= dev_id <= 20025:
        return "POC"
    return "CMP"


DEVICES = [*range(10001, 10026), *range(20001, 20026), 30001, 30002, 30003]  # from the shared contract


def _tally(mr: MatchResult, kind: str) -> tuple[int, int, int]:
    """Matched key events, false alarms and missed key events of one kind."""
    key = mr.test_key_df
    wanted = set(key[(key["kind"] == kind) & (key["causedByEventId"] == "")]["eventId"])
    tp = sum(1 for k in mr.matched_key_to_det if k in wanted)
    fp = sum(1 for x in mr.false_alarm_alerts if x["kind"] == kind)
    return tp, fp, len(wanted) - tp


def _baseline_events(rows: list[tuple[int, str, pd.Timestamp, pd.Timestamp, pd.Timestamp]]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["deviceId", "kind", "startTime", "endTime", "detectedAt"])
    for col in ("startTime", "endTime", "detectedAt"):
        df[col] = pd.to_datetime(df[col]).dt.strftime(FMT)
    df.insert(0, "eventId", [f"B{i}" for i in range(len(df))])
    return df.assign(type="UNKNOWN", score=0.5, fields="F1", reason="baseline")


def _always_on(key_df: pd.DataFrame, cfg: MatchConfig) -> dict[str, Any]:
    """A detector that raises a fresh fault alert on every device every day and never clears it."""
    days = pd.date_range(cfg.test_start, cfg.test_end, freq="D", inclusive="left")
    day = pd.Timedelta(days=1)
    events = _baseline_events([(dev, "FAULT", d, d + day, d) for dev in DEVICES for d in days])
    out = _prf_with_ci(*_tally(match_events(events, key_df, cfg), "FAULT"))
    return out | {"alerts": len(events), "note": "Finds most faults only by alarming all the time."}


def _random_baseline(key_df: pd.DataFrame, det: pd.DataFrame, cfg: MatchConfig, real_f1: float,
                     repeats: int, seed: int) -> dict[str, Any]:
    """Same number of fault alerts with the same lengths, on random devices at random times."""
    det = det[det["kind"] == "FAULT"]
    rng = np.random.default_rng(seed)
    window = (cfg.test_end - cfg.test_start).total_seconds()
    results = []
    for _ in range(repeats if len(det) else 0):
        moved = cfg.test_start + pd.to_timedelta(rng.integers(0, int(window), len(det)), unit="s")
        shift = moved - pd.DatetimeIndex(det["det_ts"])
        rows = zip(rng.choice(DEVICES, len(det)), ["FAULT"] * len(det), pd.DatetimeIndex(det["start_ts"]) + shift,
                   pd.DatetimeIndex(det["end_ts"]) + shift, moved)
        results.append(_prf_with_ci(*_tally(match_events(_baseline_events(list(rows)), key_df, cfg), "FAULT")))
    f1 = [x["f1"] for x in results]
    mean = lambda name: round(float(np.mean([x[name] for x in results])), 4) if results else 0.0
    return {
        "repeats": repeats, "seed": seed, "mean_fault_recall": mean("recall"),
        "mean_fault_precision": mean("precision"), "mean_fault_f1": mean("f1"),
        "best_fault_f1": max(f1, default=0.0),
        "share_of_repeats_as_good": round(sum(x >= real_f1 for x in f1) / len(f1), 4) if f1 else None,
    }


def score_run(
    events_df: pd.DataFrame,
    key_df: pd.DataFrame,
    config: MatchConfig | None = None,
    aliases_path: Any = None,
    random_repeats: int = 200,
    random_seed: int = 20261227,
) -> dict[str, Any]:
    """Compute full scoring report for one detector run."""
    cfg = config or MatchConfig()
    aliases = load_aliases(aliases_path)

    # Validate type codes in both key and events before scoring.
    key_pairs = [
        (f"key:{r['eventId']}", str(r["kind"]), str(r["type"]))
        for _, r in key_df.iterrows()
    ]
    evt_pairs = [
        (f"events:{r['eventId']}", str(r["kind"]), str(r["type"]))
        for _, r in events_df.iterrows()
    ] if len(events_df) > 0 else []
    unmapped = validate_type_codes(key_pairs + evt_pairs, aliases=aliases)
    if unmapped:
        raise ValueError("Unmapped event type codes found:\n" + "\n".join(unmapped))

    key_norm = key_df.copy()
    key_norm["canon_type"] = [
        normalize_type_code(str(r["type"]), str(r["kind"]), aliases) or str(r["type"])
        for _, r in key_norm.iterrows()
    ]
    evt_norm = events_df.copy()
    if len(evt_norm) > 0:
        evt_norm["canon_type"] = [
            normalize_type_code(str(r["type"]), str(r["kind"]), aliases) or str(r["type"])
            for _, r in evt_norm.iterrows()
        ]
    else:
        evt_norm["canon_type"] = pd.Series(dtype=str)

    mr = match_events(evt_norm, key_norm, config=cfg)
    test_key = mr.test_key_df
    key_lookup = {str(r["eventId"]): r for _, r in test_key.iterrows()}
    evt_norm = mr.events_df  # alerts inside the test window, with parsed times
    evt_lookup = {str(r["eventId"]): r for _, r in evt_norm.iterrows()}

    primary_faults = test_key[
        (test_key["kind"] == "FAULT") & (test_key["causedByEventId"].fillna("") == "")
    ]
    fault_key_ids = set(primary_faults["eventId"].astype(str))

    fault_tp, fault_fp, fault_fn = _tally(mr, "FAULT")
    dp_tp, dp_fp, dp_fn = _tally(mr, "DATA_PROBLEM")

    fault_metrics = _prf_with_ci(fault_tp, fault_fp, fault_fn)
    dp_metrics = _prf_with_ci(dp_tp, dp_fp, dp_fn)

    # Naming accuracy (separate from detection).
    named_correct = faults_named = 0
    wrong_names: list[dict[str, Any]] = []
    confusion: dict[str, dict[str, int]] = {}
    delays_sec: list[float] = []
    delay_shares: list[float] = []

    for k_id, d_id in sorted(mr.matched_key_to_det.items()):
        k_row = key_lookup[k_id]
        d_row = evt_lookup[d_id]
        k_type = str(k_row["canon_type"])
        d_type = str(d_row["canon_type"])
        confusion.setdefault(k_type, {})
        confusion[k_type][d_type] = confusion[k_type].get(d_type, 0) + 1

        if d_type != "UNKNOWN" and d_type == k_type:
            named_correct += 1
            faults_named += k_row["kind"] == "FAULT"
        else:
            wrong_names.append(
                {
                    "key_event_id": k_id,
                    "det_event_id": d_id,
                    "deviceId": int(k_row["deviceId"]),
                    "kind": str(k_row["kind"]),
                    "true_type": k_type,
                    "named_type": d_type,
                    "startTime": str(k_row["startTime"]),
                    "detectedAt": str(d_row["detectedAt"]),
                }
            )

        if str(k_row["kind"]) == "FAULT":
            k_start = pd.Timestamp(k_row["effective_start_ts"])
            k_end = pd.Timestamp(k_row["end_ts"])
            d_det = pd.Timestamp(d_row["det_ts"])
            delay = max(0.0, (d_det - k_start).total_seconds())
            dur = max(1.0, (k_end - k_start).total_seconds())
            delays_sec.append(delay)
            delay_shares.append(delay / dur)

    total_matched = len(mr.matched_key_to_det)
    naming_accuracy = (named_correct / total_matched) if total_matched > 0 else 0.0

    # Detection delay summary.
    delay_summary = {
        "count": len(delays_sec),
        "median_minutes": round(float(np.median(delays_sec)) / 60.0, 1) if delays_sec else None,
        "p90_minutes": round(float(np.percentile(delays_sec, 90)) / 60.0, 1) if delays_sec else None,
        "median_share_of_length": round(float(np.median(delay_shares)), 4) if delay_shares else None,
    }

    # False alarm rate per device per week + alarm duty cycle.
    n_devices = len(DEVICES)
    test_weeks = max(1e-6, (cfg.test_end - cfg.test_start).total_seconds() / (7.0 * 86400.0))
    fa_per_dev_week = len(mr.false_alarm_alerts) / (n_devices * test_weeks)

    total_device_sec = n_devices * max(1.0, (cfg.test_end - cfg.test_start).total_seconds())
    alarm_sec = 0.0
    for _, spans in evt_norm.sort_values("start_ts").groupby("deviceId"):
        covered = cfg.test_start  # overlapping alerts on one device count once
        for s_ts, e_ts in zip(spans["start_ts"], spans["end_ts"]):
            s_ts, e_ts = max(s_ts, covered), min(e_ts, cfg.test_end)
            if e_ts > s_ts:
                alarm_sec += (e_ts - s_ts).total_seconds()
                covered = e_ts
    pct_device_time_in_alarm = 100.0 * alarm_sec / total_device_sec

    # Breakdowns: by fault type, severity, device type.
    def _group_summary(group_df: pd.DataFrame) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for label, sub in group_df.groupby("_grp", sort=True):
            cnt = int(len(sub))
            hits = sum(1 for k in sub["eventId"].astype(str) if k in mr.matched_key_to_det)
            out[str(label)] = {
                "count": cnt,
                "found": hits,
                "recall": round(hits / cnt, 4) if cnt else 0.0,
                "too_small_to_judge": cnt < 5,
            }
        return out

    fault_with_grp = primary_faults.copy()
    fault_with_grp["_grp"] = fault_with_grp["canon_type"]
    by_fault_type = _group_summary(fault_with_grp)

    fault_with_sev = primary_faults.copy()
    fault_with_sev["_grp"] = fault_with_sev["severity"].astype(str)
    by_severity = _group_summary(fault_with_sev)

    fault_with_dev = primary_faults.copy()
    fault_with_dev["_grp"] = [_infer_device_type(int(x)) for x in fault_with_dev["deviceId"]]
    by_device_type = _group_summary(fault_with_dev)

    # Score cutoffs. Each one is matched again, because dropping an alert can free its fault for another.
    sweep: list[dict[str, Any]] = []
    for c in (0.0, 0.5, 0.6, 0.7, 0.8, 0.9):
        kept = evt_norm[evt_norm["score_num"] >= c].drop(columns=["start_ts", "end_ts", "det_ts", "score_num"])
        m = _prf_with_ci(*_tally(match_events(kept, key_norm, cfg), "FAULT"))
        sweep.append({"cutoff": c, **{n: m[n] for n in ("tp", "fp", "fn", "precision", "recall")}})

    # Are high scores right more often? Compare the better and worse scored halves of the judged fault alerts.
    judged = evt_norm[evt_norm["kind"] == "FAULT"].copy()
    wrong = {x["eventId"] for x in mr.false_alarm_alerts}
    judged["right"] = judged["eventId"].isin(mr.matched_det_to_key)
    judged = judged[judged["right"] | judged["eventId"].isin(wrong)]
    middle = judged["score_num"].median()
    high, low = judged[judged["score_num"] > middle]["right"], judged[judged["score_num"] <= middle]["right"]
    score_check = {
        "higher_scored": [int(high.sum()), len(high)], "lower_scored": [int(low.sum()), len(low)],
        "higher_scores_right_more_often": bool(high.mean() > low.mean()) if len(high) >= 5 and len(low) >= 5 else None,
    }

    # Missed faults list.
    missed_faults: list[dict[str, Any]] = []
    for k_id in mr.unmatched_key_ids:
        if k_id not in fault_key_ids:
            continue
        k_row = key_lookup[k_id]
        missed_faults.append(
            {
                "eventId": k_id,
                "deviceId": int(k_row["deviceId"]),
                "deviceType": _infer_device_type(int(k_row["deviceId"])),
                "type": str(k_row["canon_type"]),
                "severity": int(k_row["severity"]),
                "startTime": str(k_row["startTime"]),
                "endTime": str(k_row["endTime"]),
                "fieldsAffected": str(k_row["fieldsAffected"]),
            }
        )

    # Baselines, scored by the same matcher.
    empty = _prf_with_ci(*_tally(match_events(events_df.iloc[0:0], key_norm, cfg), "FAULT"))
    random_baseline = _random_baseline(key_norm, evt_norm, cfg, fault_metrics["f1"], random_repeats, random_seed)

    return {
        "window": {
            "test_start": cfg.test_start.strftime("%Y-%m-%d %H:%M:%S"),
            "test_end": cfg.test_end.strftime("%Y-%m-%d %H:%M:%S"),
            "grace_hours": cfg.grace_hours,
            "clipped_key_events": mr.clipped_count,
            "excluded_before_window": mr.excluded_before_window_count,
        },
        "faults": fault_metrics,
        "data_problems": dp_metrics,
        "naming": {
            "matched_total": total_matched,
            "named_correctly": named_correct,
            "faults_named_correctly": int(faults_named),
            "naming_accuracy": round(naming_accuracy, 4),
            "confusion_table": confusion,
        },
        "counts": {
            "knockon_alerts": len(mr.knockon_alerts),
            "fooled_by_decoy": len(mr.decoy_alerts),
            "kind_mixups": len(mr.kind_mixups),
            "duplicates": len(mr.duplicate_alerts),
            "false_alarms_total": len(mr.false_alarm_alerts),
        },
        "delay": delay_summary,
        "rates": {
            "false_alarms_per_device_per_week": round(fa_per_dev_week, 4),
            "pct_device_time_in_alarm": round(pct_device_time_in_alarm, 4),
        },
        "breakdowns": {
            "by_fault_type": by_fault_type,
            "by_severity": by_severity,
            "by_device_type": by_device_type,
        },
        "cutoff_sweep": sweep,
        "score_check": score_check,
        "baselines": {
            "empty": empty,
            "always_on": _always_on(key_norm, cfg),
            "random": random_baseline,
            "lift_over_random_f1": round(fault_metrics["f1"] - random_baseline["mean_fault_f1"], 4),
            "gaming_notes": {
                "recall": "Alarming everywhere raises it.",
                "precision": "Raising only one very sure alert raises it.",
                "f1": "Many long alerts can hit faults by luck, so compare with random.",
            },
        },
        "details": {
            "missed_faults": missed_faults,
            "false_alarms": mr.false_alarm_alerts,
            "wrong_names": wrong_names,
        },
    }


def compare_runs(
    run_a: str,
    events_a: pd.DataFrame,
    run_b: str,
    events_b: pd.DataFrame,
    key_df: pd.DataFrame,
    config: MatchConfig | None = None,
) -> dict[str, Any]:
    """Compare two runs on the same test key using paired McNemar-style counts."""
    cfg = config or MatchConfig()
    mr_a = match_events(events_a, key_df, config=cfg)
    mr_b = match_events(events_b, key_df, config=cfg)

    primary_fault_ids = sorted(
        mr_a.test_key_df[
            (mr_a.test_key_df["kind"] == "FAULT")
            & (mr_a.test_key_df["causedByEventId"].fillna("") == "")
        ]["eventId"].astype(str).tolist()
    )
    hits_a = set(mr_a.matched_key_to_det.keys()) & set(primary_fault_ids)
    hits_b = set(mr_b.matched_key_to_det.keys()) & set(primary_fault_ids)

    both = sum(1 for k in primary_fault_ids if k in hits_a and k in hits_b)
    only_a = sum(1 for k in primary_fault_ids if k in hits_a and k not in hits_b)
    only_b = sum(1 for k in primary_fault_ids if k not in hits_a and k in hits_b)
    neither = sum(1 for k in primary_fault_ids if k not in hits_a and k not in hits_b)

    discordant = only_a + only_b
    if discordant == 0:
        p_value = 1.0
    else:
        # Exact two-sided binomial test against p = 0.5 on discordant pairs.
        k_min = min(only_a, only_b)
        cdf = sum(math.comb(discordant, i) * (0.5 ** discordant) for i in range(0, k_min + 1))
        p_value = min(1.0, 2.0 * cdf)

    verdict = "no clear difference" if p_value >= 0.05 else (
        f"{run_b} leads" if only_b > only_a else f"{run_a} leads"
    )
    return {
        "runs": [run_a, run_b],
        "key_fault_count": len(primary_fault_ids),
        "both": both,
        "only_first": only_a,
        "only_second": only_b,
        "neither": neither,
        "discordant": discordant,
        "paired_test": "exact binomial (McNemar discordant pairs, p=0.5)",
        "p_value": round(p_value, 4),
        "verdict": verdict,
    }

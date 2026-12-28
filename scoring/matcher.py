"""Deterministic, order-independent one-to-one event matching."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

import pandas as pd

FMT = "%Y-%m-%d %H:%M:%S"


@dataclass(frozen=True)
class MatchConfig:
    test_start: pd.Timestamp = pd.Timestamp("2026-06-22 00:00:00")
    test_end: pd.Timestamp = pd.Timestamp("2026-08-30 00:00:00")
    grace_hours: float = 24.0


@dataclass
class MatchResult:
    test_key_df: pd.DataFrame
    events_df: pd.DataFrame  # alerts raised inside the test window, with parsed times
    clipped_count: int
    excluded_before_window_count: int
    matched_key_to_det: dict[str, str]
    matched_det_to_key: dict[str, str]
    knockon_alerts: list[dict[str, Any]]
    decoy_alerts: list[dict[str, Any]]
    kind_mixups: list[dict[str, Any]]
    duplicate_alerts: list[dict[str, Any]]
    false_alarm_alerts: list[dict[str, Any]]
    unmatched_key_ids: list[str]


def best_assignment(weights: list[list[int]]) -> list[tuple[int, int]]:
    """Hungarian method: pick row-column pairs with the largest total weight. Zero means not allowed.

    Weights are Python integers, so nothing is lost to rounding.
    """
    rows, cols = len(weights), len(weights[0]) if weights else 0
    if not rows or not cols:
        return []
    if rows > cols:
        return sorted((r, c) for c, r in best_assignment([list(col) for col in zip(*weights)]))
    inf = 1 + 4 * (rows + 1) * (1 + max(max(r) for r in weights))
    u, v, owner, back = [0] * (rows + 1), [0] * (cols + 1), [0] * (cols + 1), [0] * (cols + 1)
    for i in range(1, rows + 1):
        owner[0], j0 = i, 0
        low, used = [inf] * (cols + 1), [False] * (cols + 1)
        while True:
            used[j0] = True
            i0, delta, j1 = owner[j0], inf, 0
            for j in range(1, cols + 1):
                if not used[j]:
                    cost = -weights[i0 - 1][j - 1] - u[i0] - v[j]
                    if cost < low[j]:
                        low[j], back[j] = cost, j0
                    if low[j] < delta:
                        delta, j1 = low[j], j
            for j in range(cols + 1):
                if used[j]:
                    u[owner[j]] += delta
                    v[j] -= delta
                else:
                    low[j] -= delta
            j0 = j1
            if owner[j0] == 0:
                break
        while j0:
            owner[j0] = owner[back[j0]]
            j0 = back[j0]
    return sorted((owner[j] - 1, j - 1) for j in range(1, cols + 1) if owner[j] and weights[owner[j] - 1][j - 1] > 0)


def prepare_test_key(key_df: pd.DataFrame, config: MatchConfig) -> tuple[pd.DataFrame, int, int]:
    """Keep key events that touch the test window, clipping those that cross its start."""
    df = key_df.copy()
    df["eventId"] = df["eventId"].astype(str)
    df["deviceId"] = df["deviceId"].astype(int)
    df["kind"] = df["kind"].astype(str).str.strip().str.upper()
    df["causedByEventId"] = df["causedByEventId"].fillna("").astype(str).str.strip()
    df["start_ts"] = pd.to_datetime(df["startTime"], format=FMT)
    df["end_ts"] = pd.to_datetime(df["endTime"], format=FMT)
    before = df["end_ts"] < config.test_start
    df = df[~before & (df["start_ts"] < config.test_end)].copy()
    clipped = df["start_ts"] < config.test_start
    df["effective_start_ts"] = df["start_ts"].where(~clipped, config.test_start)
    df = df.sort_values(["deviceId", "effective_start_ts", "eventId"]).reset_index(drop=True)
    return df, int(clipped.sum()), int(before.sum())


def prepare_events(events_df: pd.DataFrame, config: MatchConfig) -> pd.DataFrame:
    """Parse alerts and keep those raised inside the test window."""
    df = events_df.copy()
    if df["eventId"].duplicated().any():
        raise ValueError("Events file has duplicate eventId values")
    df["eventId"] = df["eventId"].astype(str)
    df["deviceId"] = df["deviceId"].astype(int)
    df["kind"] = df["kind"].astype(str).str.strip().str.upper()
    for new, old in (("start_ts", "startTime"), ("end_ts", "endTime"), ("det_ts", "detectedAt")):
        df[new] = pd.to_datetime(df[old], format=FMT)
    df["score_num"] = pd.to_numeric(df["score"], errors="coerce").fillna(0.0).astype(float)
    df = df[(df["det_ts"] >= config.test_start) & (df["det_ts"] < config.test_end)]
    return df.sort_values(["deviceId", "det_ts", "start_ts", "eventId"]).reset_index(drop=True)


def match_events(events_df: pd.DataFrame, key_df: pd.DataFrame, config: MatchConfig | None = None) -> MatchResult:
    """Match detected events against the answer key inside the test window."""
    cfg = config or MatchConfig()
    key, clipped, before = prepare_test_key(key_df, cfg)
    det = prepare_events(events_df, cfg)
    grace = int(cfg.grace_hours * 3600)

    def seconds(col: pd.Series) -> list[int]:
        return ((col - pd.Timestamp(0)) // pd.Timedelta(seconds=1)).tolist()

    keys_on, dets_on = defaultdict(list), defaultdict(list)
    for k in zip(key["eventId"], key["deviceId"], key["kind"], key["causedByEventId"] != "",
                 seconds(key["effective_start_ts"]), seconds(key["end_ts"])):
        keys_on[k[1]].append(k)
    for d in zip(det["eventId"], det["deviceId"], det["kind"], seconds(det["start_ts"]), seconds(det["end_ts"]),
                 seconds(det["det_ts"])):
        dets_on[d[1]].append(d)

    def touches(k: tuple, d: tuple) -> bool:
        """Raised between the start and the end plus grace, with spans that meet inside that stretch."""
        return k[4] <= d[5] <= k[5] + grace and d[3] <= k[5] + grace and d[4] >= k[4]

    k2d: dict[str, str] = {}
    d2k: dict[str, str] = {}
    label: dict[str, tuple[str, str]] = {}
    last = int((cfg.test_end - pd.Timestamp(0)).total_seconds())
    for dev, alerts in dets_on.items():
        for kind in ("FAULT", "DATA_PROBLEM"):
            ks = [k for k in keys_on[dev] if k[2] == kind and not k[3]]
            ds = [d for d in alerts if d[2] == kind and any(touches(k, d) for k in ks)]
            if not ds:
                continue
            # Most matches first, then most real overlap (without the grace), then earliest detection.
            size = min(len(ks), len(ds)) + 1
            lead = size * (last + 1)
            count = size * lead * (last + 1)
            grid = [[count + max(0, min(k[5], d[4]) - max(k[4], d[3])) * lead + last - d[5] if touches(k, d) else 0
                     for d in ds] for k in ks]
            for r, c in best_assignment(grid):
                k2d[ks[r][0]], d2k[ds[c][0]] = ds[c][0], ks[r][0]
        for d in alerts:
            if d[0] in d2k:
                continue
            near = [k for k in keys_on[dev] if touches(k, d)]
            primary = [k for k in near if not k[3] and k[2] != "DECOY"]
            for name, found in (
                ("duplicate", [k for k in primary if k[2] == d[2]]),
                ("knockon", [k for k in near if k[3] and k[2] != "DECOY"]),
                ("kind_mixup", primary),
                ("decoy", [k for k in near if k[2] == "DECOY"]),
            ):
                if found:
                    label[d[0]] = (name, found[0][0])
                    break
            else:
                label[d[0]] = ("unmatched", "")

    lists: dict[str, list[dict[str, Any]]] = {n: [] for n in ("duplicate", "knockon", "kind_mixup", "decoy", "unmatched")}
    false_alarms = []
    plain = [c for c in det.columns if c not in ("start_ts", "end_ts", "det_ts", "score_num")]
    for row in det[plain].to_dict("records"):
        if row["eventId"] in label:
            name, key_id = label[row["eventId"]]
            entry = {"det_event_id": row["eventId"], "key_event_id": key_id, "reason_class": name, **row}
            lists[name].append(entry)
            if name in ("kind_mixup", "decoy", "unmatched"):
                false_alarms.append(entry)

    wanted = key[key["kind"].isin(["FAULT", "DATA_PROBLEM"]) & (key["causedByEventId"] == "")]["eventId"]
    return MatchResult(
        test_key_df=key, events_df=det, clipped_count=clipped, excluded_before_window_count=before,
        matched_key_to_det=k2d, matched_det_to_key=d2k, knockon_alerts=lists["knockon"],
        decoy_alerts=lists["decoy"], kind_mixups=lists["kind_mixup"], duplicate_alerts=lists["duplicate"],
        false_alarm_alerts=false_alarms, unmatched_key_ids=sorted(set(wanted) - set(k2d)),
    )

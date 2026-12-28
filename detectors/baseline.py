"""Plain, explainable physics + robust-statistics baseline detector.

Reads only store/ frames and devices.parquet. Strictly causal: every event's
detectedAt is the timestamp of the latest row actually examined when raising it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from detectors.base import Detector, Event, load_settings


@dataclass
class _DeviceBaseline:
    medians: dict[str, float]
    mads: dict[str, float]
    hour_offsets: dict[str, np.ndarray]
    meter_c: float | None = None
    slope_per_day: dict[str, float] = None  # type: ignore[assignment]


def _robust_mad(arr: np.ndarray, floor_frac: float, med: float) -> float:
    finite = arr[np.isfinite(arr)]
    if finite.size == 0:
        return max(abs(med) * floor_frac, 1e-6)
    mad = float(np.median(np.abs(finite - np.median(finite)))) * 1.4826
    floor = max(abs(med) * floor_frac, 1e-6)
    return max(mad, floor)


def _ewma(arr: np.ndarray, alpha: float) -> np.ndarray:
    out = np.empty_like(arr, dtype=np.float64)
    if arr.size == 0:
        return out
    prev = float(arr[0]) if np.isfinite(arr[0]) else 0.0
    out[0] = prev
    for i in range(1, arr.size):
        v = arr[i]
        if np.isfinite(v):
            prev = alpha * float(v) + (1.0 - alpha) * prev
        out[i] = prev
    return out


def _num_col(df: pd.DataFrame, col: str) -> np.ndarray:
    if col not in df.columns:
        return np.full(len(df), np.nan, dtype=np.float64)
    return pd.to_numeric(df[col], errors="coerce").to_numpy(dtype=np.float64)


def _str_col(df: pd.DataFrame, col: str, default: str = "") -> list[str]:
    if col not in df.columns:
        return [default] * len(df)
    return [("" if pd.isna(v) else str(v).strip()) for v in df[col].tolist()]


def _bool_col(df: pd.DataFrame, col: str) -> np.ndarray:
    if col not in df.columns:
        return np.zeros(len(df), dtype=bool)
    out = np.zeros(len(df), dtype=bool)
    for i, v in enumerate(df[col].tolist()):
        if v is True or (isinstance(v, str) and v.strip().lower() == "true"):
            out[i] = True
    return out


def _contiguous_runs(mask: np.ndarray, min_len: int = 1) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    n = mask.size
    i = 0
    while i < n:
        if not mask[i]:
            i += 1
            continue
        j = i + 1
        while j < n and mask[j]:
            j += 1
        if (j - i) >= min_len:
            runs.append((i, j - 1))
        i = j
    return runs


def _merge_intervals(
    items: list[dict[str, Any]],
    times: pd.DatetimeIndex,
    gap_minutes: float,
) -> list[dict[str, Any]]:
    if not items:
        return []
    items_sorted = sorted(items, key=lambda x: (x["deviceId"], x["type"], x["start_idx"], x["end_idx"]))
    merged: list[dict[str, Any]] = [items_sorted[0].copy()]
    gap_td = pd.Timedelta(minutes=gap_minutes)
    for cur in items_sorted[1:]:
        prev = merged[-1]
        same = prev["deviceId"] == cur["deviceId"] and prev["type"] == cur["type"]
        close = (times[cur["start_idx"]] - times[prev["end_idx"]]) <= gap_td
        if same and close:
            prev["end_idx"] = max(prev["end_idx"], cur["end_idx"])
            prev["det_idx"] = min(prev["det_idx"], cur["det_idx"])
            prev["score"] = max(prev["score"], cur["score"])
            fset = set(prev["fields"].split(";")) | set(cur["fields"].split(";"))
            prev["fields"] = ";".join(sorted(fset))
        else:
            merged.append(cur.copy())
    return merged


class BaselineDetector(Detector):
    """Physics + robust-statistics baseline detector."""

    name = "baseline"

    def __init__(self, settings: dict[str, Any] | None = None) -> None:
        self.settings = settings or load_settings()
        self.baselines: dict[int, _DeviceBaseline] = {}
        self.fit_end_ts: pd.Timestamp = pd.Timestamp(self.settings["windows"]["fit_end"])
        fit_start = pd.Timestamp(self.settings["windows"]["fit_start"])
        self.fit_mid_ts: pd.Timestamp = fit_start + (self.fit_end_ts - fit_start) / 2
        self.test_start_ts: pd.Timestamp = pd.Timestamp(self.settings["windows"]["test_start"])
        self.test_end_ts: pd.Timestamp = pd.Timestamp(self.settings["windows"]["test_end"])

    def _fit_one(self, dev_id: int, type_code: str, df: pd.DataFrame) -> _DeviceBaseline:
        cfg_b = self.settings["baseline"]
        floor_frac = float(cfg_b["mad_floor_frac"])
        fit_df = df[df.index < self.fit_end_ts]
        if fit_df.empty:
            fit_df = df

        num_cols = [c for c in fit_df.columns if c.startswith("F")]
        medians: dict[str, float] = {}
        mads: dict[str, float] = {}
        hour_offsets: dict[str, np.ndarray] = {}
        slopes: dict[str, float] = {}

        hours = fit_df.index.hour.to_numpy() if len(fit_df) else np.zeros(0, dtype=int)
        t_days = (
            (fit_df.index - fit_df.index[0]).total_seconds().to_numpy() / 86400.0
            if len(fit_df) > 1
            else np.zeros(len(fit_df), dtype=np.float64)
        )

        for col in num_cols:
            arr = _num_col(fit_df, col)
            finite = arr[np.isfinite(arr)]
            med = float(np.median(finite)) if finite.size else 0.0
            mad = _robust_mad(arr, floor_frac, med)
            medians[col] = med
            mads[col] = mad

            # Day/night cycle: median residual by hour of day (for thermal/pressure tags).
            h_off = np.zeros(24, dtype=np.float64)
            if finite.size >= 24:
                for h in range(24):
                    m = (hours == h) & np.isfinite(arr)
                    if np.any(m):
                        h_off[h] = float(np.median(arr[m]) - med)
            hour_offsets[col] = h_off

            # Slow decline slope (units per day) on meter tags.
            slope = 0.0
            if type_code == "MTR" and t_days.size >= 10 and np.ptp(t_days) > 1.0:
                valid = np.isfinite(arr)
                if np.sum(valid) >= 10:
                    slope = float(np.polyfit(t_days[valid], arr[valid], 1)[0])
            slopes[col] = slope

        meter_c: float | None = None
        if type_code == "MTR":
            f1 = _num_col(fit_df, "F1")
            f2 = _num_col(fit_df, "F2")
            f4 = _num_col(fit_df, "F4")
            denom = np.sqrt(np.maximum(f1 * f2, 0.0))
            valid = (denom > 1.0) & (f4 > 1.0) & np.isfinite(denom) & np.isfinite(f4)
            if np.any(valid):
                meter_c = float(np.median(f4[valid] / denom[valid]))

        return _DeviceBaseline(
            medians=medians,
            mads=mads,
            hour_offsets=hour_offsets,
            meter_c=meter_c,
            slope_per_day=slopes,
        )

    def fit(self, frames: dict[int, pd.DataFrame], devices: pd.DataFrame) -> None:
        self.baselines.clear()
        dev_meta = {int(r["deviceId"]): r for _, r in devices.iterrows()}
        for dev_id, df in frames.items():
            meta = dev_meta.get(dev_id)
            type_code = str(meta["typeCode"]) if meta is not None else self._infer_type(dev_id)
            self.baselines[dev_id] = self._fit_one(dev_id, type_code, df)

    @staticmethod
    def _infer_type(dev_id: int) -> str:
        if 10001 <= dev_id <= 10025:
            return "MTR"
        if 20001 <= dev_id <= 20025:
            return "POC"
        return "CMP"

    def _detect_data_problems(
        self,
        dev_id: int,
        type_code: str,
        df: pd.DataFrame,
        base: _DeviceBaseline,
    ) -> tuple[list[dict[str, Any]], np.ndarray]:
        cfg_dp = self.settings["data_problems"]
        times = pd.DatetimeIndex(df.index)
        n = len(df)
        blocked = np.zeros(n, dtype=bool)
        raw_events: list[dict[str, Any]] = []
        # Stopped equipment holds steady readings and moves away from normal; that is not a sensor problem.
        up = np.array([st not in ("DOWN", "IDLE", "SHUT_IN") for st in _str_col(df, "S1")], dtype=bool)

        # 1. Dropouts: gaps > threshold between consecutive rows.
        gap_min = float(cfg_dp["dropout_gap_minutes"])
        if n >= 2:
            dt_min = (times[1:] - times[:-1]).total_seconds() / 60.0
            for i, g in enumerate(dt_min):
                if g > gap_min:
                    blocked[i + 1] = True
                    raw_events.append(
                        {
                            "deviceId": dev_id,
                            "kind": "DATA_PROBLEM",
                            "type": "DROPOUT",
                            "start_idx": i,
                            "end_idx": i + 1,
                            "det_idx": i + 1,
                            "score": min(1.0, 0.65 + (g - gap_min) / 240.0),
                            "fields": "F1;F4" if type_code == "MTR" else "F1",
                            "reason": f"Gap of {g:.0f} min between consecutive rows exceeds {gap_min:.0f} min threshold.",
                        }
                    )

        num_cols = [c for c in df.columns if c.startswith("F")]
        frozen_runs = int(cfg_dp["frozen_min_runs"])
        spike_on = float(cfg_dp["spike_z_on"])
        drift_floor = float(cfg_dp["drift_min_z"])
        drift_margin = float(cfg_dp["drift_fit_margin"])
        drift_confirm = int(cfg_dp["drift_confirm_rows"])

        for col in num_cols:
            arr = _num_col(df, col)
            med = base.medians.get(col, 0.0)
            mad = base.mads.get(col, 1.0)
            h_off = base.hour_offsets.get(col, np.zeros(24, dtype=np.float64))

            # 1b. Blank readings inside otherwise complete rows.
            blank_min = int(self.settings["persistence_and_merge"]["min_confirm_rows"])
            for s, e in _contiguous_runs(~np.isfinite(arr), min_len=blank_min):
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "DATA_PROBLEM",
                        "type": "DROPOUT",
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": s + blank_min - 1,
                        "score": 0.80,
                        "fields": col,
                        "reason": f"{col} blank for {blank_min} or more consecutive rows.",
                    }
                )

            # Yesterday's volume is held all day by design, so it cannot be judged as a live sensor.
            if type_code == "MTR" and col == "F5":
                continue

            # 2. Frozen values: consecutive identical non-zero finite values.
            eq = np.zeros(n, dtype=bool)
            for i in range(1, n):
                if np.isfinite(arr[i]) and np.isfinite(arr[i - 1]) and arr[i] == arr[i - 1] and abs(arr[i]) > 1e-6 and up[i]:
                    eq[i] = True
            for s, e in _contiguous_runs(eq, min_len=frozen_runs - 1):
                start_i = max(0, s - 1)
                det_i = start_i + frozen_runs - 1
                blocked[det_i : e + 1] = True
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "DATA_PROBLEM",
                        "type": "FROZEN_VALUE",
                        "start_idx": start_i,
                        "end_idx": e,
                        "det_idx": det_i,
                        "score": min(1.0, 0.70 + (e - start_i) / 48.0),
                        "fields": col,
                        "reason": f"{col} held constant at {arr[det_i]:.3f} for {frozen_runs} or more samples.",
                    }
                )

            # 3. Spikes: short-window deviation vs neighbors (not sustained step).
            z_robust = np.abs(arr - med) / mad
            for i in range(1, n - 1):
                if not np.isfinite(z_robust[i]):
                    continue
                prev_ok = np.isfinite(arr[i - 1]) and abs(arr[i - 1] - med) / mad < spike_on * 0.6
                next_ok = np.isfinite(arr[i + 1]) and abs(arr[i + 1] - med) / mad < spike_on * 0.6
                if z_robust[i] >= spike_on and prev_ok and next_ok:
                    blocked[i + 1] = True  # known only once the next reading is back to normal
                    raw_events.append(
                        {
                            "deviceId": dev_id,
                            "kind": "DATA_PROBLEM",
                            "type": "SPIKE",
                            "start_idx": i,
                            "end_idx": i,
                            "det_idx": i + 1,
                            "score": min(1.0, 0.65 + (z_robust[i] - spike_on) / 10.0),
                            "fields": col,
                            "reason": f"{col} spiked to {arr[i]:.2f} (robust z={z_robust[i]:.1f} vs baseline {med:.2f}).",
                        }
                    )

        # 4. Sensor drift: one sensor walks away by itself while the rest of the device stays normal.
        # Meter rate is calculated from the two pressures, so it is not an independent witness.
        sensors = [c for c in num_cols if not (type_code == "MTR" and c in ("F4", "F5"))]
        hours = times.hour.to_numpy()
        age = (times - self.fit_mid_ts).total_seconds().to_numpy() / 86400.0
        resid = {}
        for col in sensors:
            h_off = base.hour_offsets.get(col, np.zeros(24, dtype=np.float64))
            slope = (base.slope_per_day or {}).get(col, 0.0)
            z = (_num_col(df, col) - base.medians.get(col, 0.0) - slope * age - h_off[hours]) / base.mads.get(col, 1.0)
            resid[col] = np.where(up, z, np.nan)
        # A one-day median ignores short faults and the day/night swing. Each sensor's own fit window sets its limit.
        slow = {c: pd.Series(z, index=df.index).rolling("24h", min_periods=48).median().to_numpy() for c, z in resid.items()}
        fit_rows = np.asarray(df.index < self.fit_end_ts)
        moving = {c: np.abs(_ewma(z, alpha=0.1)) > float(cfg_dp["drift_witness_z"]) for c, z in resid.items()}
        for col in sensors:
            alone = ~np.any([m for c, m in moving.items() if c != col], axis=0)
            seen = np.abs(slow[col][fit_rows])
            seen = seen[np.isfinite(seen)]
            limit = max(drift_floor, drift_margin * float(np.quantile(seen, 0.95))) if seen.size else drift_floor
            drift_mask = np.isfinite(slow[col]) & (np.abs(slow[col]) > limit)
            for s, e in _contiguous_runs(drift_mask, min_len=drift_confirm):
                if not alone[s + drift_confirm - 1]:
                    continue
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "DATA_PROBLEM",
                        "type": "SENSOR_DRIFT",
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": s + drift_confirm - 1,
                        "score": 0.55,
                        "fields": col,
                        "reason": f"{col} moved slowly away from its own baseline while other sensors stayed normal.",
                    }
                )

        return raw_events, blocked

    def _detect_physics_faults(
        self,
        dev_id: int,
        type_code: str,
        df: pd.DataFrame,
        base: _DeviceBaseline,
        blocked: np.ndarray,
        compressor_down_wells: dict[int, np.ndarray],
    ) -> list[dict[str, Any]]:
        cfg_p = self.settings["physics"]
        cfg_m = self.settings["persistence_and_merge"]
        confirm = int(cfg_m["min_confirm_rows"])
        suppress_ko = bool(cfg_m["suppress_knockon_rate_loss"])
        n = len(df)
        raw_events: list[dict[str, Any]] = []

        if type_code == "MTR":
            # Rate against the meter's own trailing normal. F4 is calculated from F1 and F2, so
            # F4 / sqrt(F1 * F2) stays constant through real faults and cannot reveal them.
            f1 = _num_col(df, "F1")
            f2 = _num_col(df, "F2")
            f4 = _num_col(df, "F4")
            s1 = _str_col(df, "S1")
            level = f"{int(cfg_p['meter_trailing_days'])}D"
            normal = pd.Series(f4, index=df.index).rolling(level, min_periods=48).median().to_numpy()
            f1_normal = pd.Series(f1, index=df.index).rolling(level, min_periods=48).median().to_numpy()
            with np.errstate(divide="ignore", invalid="ignore"):
                ratio = np.where(normal > 1.0, f4 / normal, np.nan)
            ratio_smooth = _ewma(ratio, alpha=0.25)
            choppy = pd.Series(ratio).rolling(12, min_periods=6).std().to_numpy()
            fit_rows = np.asarray(df.index < self.fit_end_ts)
            usual = choppy[fit_rows & np.isfinite(choppy)]
            usual_chop = float(np.median(usual)) if usual.size else 0.0

            ko_mask = compressor_down_wells.get(dev_id, np.zeros(n, dtype=bool))
            flowing = np.array([st != "SHUT_IN" for st in s1], dtype=bool)

            # METER_FREEZE: severe drop in ratio & low F1 while flowing and not blocked by data problem.
            freeze_mask = (
                flowing
                & (~blocked)
                & (~(suppress_ko & ko_mask))
                & (ratio_smooth < float(cfg_p["meter_freeze_c_ratio"]))
                & (f1 < f1_normal * 0.55)
            )
            for s, e in _contiguous_runs(freeze_mask, min_len=confirm):
                d = s + confirm - 1
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "FAULT",
                        "type": "METER_FREEZE",
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": d,
                        "score": 0.72,
                        "fields": "F1;F4",
                        "reason": f"Meter rate ratio {ratio_smooth[d]:.2f} and F1={f1[d]:.1f} indicate plugging/freeze.",
                    }
                )

            # STUCK_VALVE: sharp drop in F1 and F4 while flowing, outside compressor knock-on.
            valve_mask = (
                flowing
                & (~blocked)
                & (~freeze_mask)
                & (~(suppress_ko & ko_mask))
                & (ratio_smooth < float(cfg_p["meter_c_ratio_low"]))
                & (f1 < f1_normal * 0.65)
            )
            for s, e in _contiguous_runs(valve_mask, min_len=confirm):
                d = s + confirm - 1
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "FAULT",
                        "type": "STUCK_VALVE",
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": d,
                        "score": 0.62,
                        "fields": "F1;F4;S1",
                        "reason": f"Rate at {ratio_smooth[d]:.2f} of recent normal, below {cfg_p['meter_c_ratio_low']:.2f} with flowing status.",
                    }
                )

            # LIQUID_LOADING: elevated static pressure F2 with suppressed rate ratio.
            liq_mask = (
                flowing
                & (~blocked)
                & (~(suppress_ko & ko_mask))
                & (~freeze_mask)
                & (~valve_mask)
                & (ratio_smooth < 0.85)
                & (choppy > max(float(cfg_p["liquid_choppy_ratio"]) * usual_chop, 0.01))
            )
            for s, e in _contiguous_runs(liq_mask, min_len=confirm):
                d = s + confirm - 1
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "FAULT",
                        "type": "LIQUID_LOADING",
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": d,
                        "score": 0.58,
                        "fields": "F1;F4",
                        "reason": f"Rate fell to {ratio_smooth[d]:.2f} of recent normal and became erratic.",
                    }
                )

        elif type_code == "POC":
            # Physics check: rodlift fillage, rod load range, motor current, and tubing pressure.
            f2 = _num_col(df, "F2")
            f3 = _num_col(df, "F3")
            f4 = _num_col(df, "F4")
            f5 = _num_col(df, "F5")
            f6 = _num_col(df, "F6")
            f7 = _num_col(df, "F7")
            f8 = _num_col(df, "F8")
            s1 = _str_col(df, "S1")
            b1 = _bool_col(df, "B1")
            pumping = np.array([st == "PUMPING" for st in s1], dtype=bool)

            f3_med = max(base.medians.get("F3", 24500.0), 1.0)
            f6_med = base.medians.get("F6", 38.0)
            f6_mad = base.mads.get("F6", 3.5)
            f7_med = base.medians.get("F7", 185.0)
            f7_mad = base.mads.get("F7", 12.0)

            # PARTED_RODS: collapse of peak rod load (and alarm) while pumping.
            parted_mask = pumping & (~blocked) & ((f3 / f3_med) < float(cfg_p["poc_load_parted_ratio"])) & (b1 | (f4 < base.medians.get("F4", 9800.0) * 0.45))
            for s, e in _contiguous_runs(parted_mask, min_len=confirm):
                d = s + confirm - 1
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "FAULT",
                        "type": "PARTED_RODS",
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": d,
                        "score": 0.78,
                        "fields": "F3;F4;B1",
                        "reason": f"Peak rod load F3={f3[d]:.0f} lbf ({f3[d]/f3_med:.2f}x baseline) signals parted rods.",
                    }
                )

            # MOTOR_OVERLOAD: sustained high motor current z-score.
            f6_z = _ewma((f6 - f6_med) / f6_mad, alpha=0.3)
            overload_mask = pumping & (~blocked) & (f6_z >= float(cfg_p["poc_current_overload_z"]))
            for s, e in _contiguous_runs(overload_mask, min_len=confirm):
                d = s + confirm - 1
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "FAULT",
                        "type": "MOTOR_OVERLOAD",
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": d,
                        "score": 0.72,
                        "fields": "F6;B1",
                        "reason": f"Motor current F6={f6[d]:.1f} A (smoothed z={f6_z[d]:.1f}) indicates overload.",
                    }
                )

            # TUBING_LEAK: tubing pressure drops significantly with reduced rod load.
            f7_z = _ewma((f7 - f7_med) / f7_mad, alpha=0.25)
            leak_mask = pumping & (~blocked) & (~parted_mask) & (f7_z <= float(cfg_p["poc_tubing_leak_drop_z"])) & (f3 < f3_med * 0.92)
            for s, e in _contiguous_runs(leak_mask, min_len=confirm):
                d = s + confirm - 1
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "FAULT",
                        "type": "TUBING_LEAK",
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": d,
                        "score": 0.62,
                        "fields": "F7;F3",
                        "reason": f"Tubing pressure F7={f7[d]:.1f} PSIG (z={f7_z[d]:.1f}) fell with rod load.",
                    }
                )

            # GAS_INTERFERENCE vs PUMP_WEAR: low fillage; note tags cannot always separate them cleanly.
            fill_smooth = _ewma(f5, alpha=0.25)
            low_fill = pumping & (~blocked) & (~parted_mask) & (fill_smooth < float(cfg_p["poc_fillage_low"]))
            for s, e in _contiguous_runs(low_fill, min_len=confirm):
                d = s + confirm - 1
                longer_run = f2[d] > base.medians.get("F2", 84.0) + 1.5 * base.mads.get("F2", 4.0)
                etype = "PUMP_WEAR" if longer_run else "GAS_INTERFERENCE"
                score = 0.52 if longer_run else 0.56
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "FAULT",
                        "type": etype,
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": d,
                        "score": score,
                        "fields": "F5;F2;F3",
                        "reason": f"Fillage F5={fill_smooth[d]:.1f}% and runtime F2={f2[d]:.1f}% (gas/wear overlap).",
                    }
                )

            # LIQUID_LOADING on POC: casing pressure buildup with low fillage.
            f8_med = base.medians.get("F8", 95.0)
            f8_mad = base.mads.get("F8", 8.0)
            poc_liq = pumping & (~blocked) & ((f8 - f8_med) / f8_mad > 3.5) & (fill_smooth < 72.0)
            for s, e in _contiguous_runs(poc_liq, min_len=confirm):
                d = s + confirm - 1
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "FAULT",
                        "type": "LIQUID_LOADING",
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": d,
                        "score": 0.55,
                        "fields": "F8;F5",
                        "reason": f"Casing pressure F8={f8[d]:.1f} PSIG rose with fillage {fill_smooth[d]:.1f}%.",
                    }
                )

        elif type_code == "CMP":
            # Physics check: vibration, oil pressure vs speed, cooling temps, and trips.
            f3 = _num_col(df, "F3")
            f4 = _num_col(df, "F4")
            f5 = _num_col(df, "F5")
            f6 = _num_col(df, "F6")
            f7 = _num_col(df, "F7")
            f8 = _num_col(df, "F8")
            s1 = _str_col(df, "S1")
            s2 = _str_col(df, "S2")
            b1 = _bool_col(df, "B1")

            # COMPRESSOR_TRIP: ESD active, shutdown code != NONE, or DOWN with zero speed.
            trip_mask = np.array(
                [
                    bool(b1[i]) or (s2[i] not in ("", "NONE")) or (s1[i] == "DOWN" and (not np.isfinite(f4[i]) or f4[i] <= 1.0))
                    for i in range(n)
                ],
                dtype=bool,
            )
            for s, e in _contiguous_runs(trip_mask, min_len=1):
                d = s
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "FAULT",
                        "type": "OIL_PRESSURE_LOSS" if "OIL" in s2[s] else "COMPRESSOR_TRIP",
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": d,
                        "score": 0.92,
                        "fields": "S1;S2;B1;F4",
                        "reason": f"Compressor trip/shutdown observed (status={s1[d]}, code={s2[d] or 'NONE'}, ESD={b1[d]}).",
                    }
                )

            running = (~trip_mask) & (~blocked)
            f8_z = _ewma((f8 - base.medians.get("F8", 0.35)) / base.mads.get("F8", 0.05), alpha=0.2)
            for s, e in _contiguous_runs(running & (f8_z >= float(cfg_p["cmp_vib_z_on"])), min_len=confirm):
                d = s + confirm - 1
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "FAULT",
                        "type": "BEARING_WEAR",
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": d,
                        "score": 0.74,
                        "fields": "F8;F6",
                        "reason": f"Frame vibration F8={f8[d]:.2f} g (smoothed z={f8_z[d]:.1f}) indicates bearing wear.",
                    }
                )

            f5_z = _ewma((f5 - base.medians.get("F5", 58.0)) / base.mads.get("F5", 2.5), alpha=0.25)
            for s, e in _contiguous_runs(running & (f5_z <= float(cfg_p["cmp_oil_drop_z"])), min_len=confirm):
                d = s + confirm - 1
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "FAULT",
                        "type": "OIL_PRESSURE_LOSS",
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": d,
                        "score": 0.76,
                        "fields": "F5;F4",
                        "reason": f"Oil pressure F5={f5[d]:.1f} PSIG (z={f5_z[d]:.1f}) dropped while running.",
                    }
                )

            f7_z = _ewma((f7 - base.medians.get("F7", 182.0)) / base.mads.get("F7", 5.0), alpha=0.2)
            f6_z = _ewma((f6 - base.medians.get("F6", 178.0)) / base.mads.get("F6", 5.0), alpha=0.2)
            f3_z = _ewma((f3 - base.medians.get("F3", 265.0)) / base.mads.get("F3", 8.0), alpha=0.2)
            cool_mask = running & (f7_z >= float(cfg_p["cmp_cool_z_on"])) & ((f6_z >= 2.5) | (f3_z >= 2.5))
            for s, e in _contiguous_runs(cool_mask, min_len=confirm):
                d = s + confirm - 1
                raw_events.append(
                    {
                        "deviceId": dev_id,
                        "kind": "FAULT",
                        "type": "COOLING_FAULT",
                        "start_idx": s,
                        "end_idx": e,
                        "det_idx": d,
                        "score": 0.68,
                        "fields": "F7;F6;F3",
                        "reason": f"Coolant F7={f7[d]:.1f} degF (z={f7_z[d]:.1f}) and oil/discharge temps elevated.",
                    }
                )

        return raw_events

    def _build_compressor_well_masks(
        self,
        frames: dict[int, pd.DataFrame],
        devices: pd.DataFrame,
    ) -> dict[int, np.ndarray]:
        """Map each meter to a mask of when its compressor or its own rodlift is stopped, plus settling time."""
        masks: dict[int, np.ndarray] = {}
        well_to_comp: dict[int, int] = {}
        for _, r in devices.iterrows():
            if str(r["typeCode"]) == "MTR" and pd.notna(r.get("compressorId")):
                well_to_comp[int(r["deviceId"])] = int(r["compressorId"])

        well_to_poc = {
            int(r["well"]): int(r["deviceId"]) for _, r in devices.iterrows()
            if str(r["typeCode"]) == "POC" and pd.notna(r.get("well"))
        }
        well_of = {int(r["deviceId"]): int(r["well"]) for _, r in devices.iterrows() if pd.notna(r.get("well"))}
        settle = pd.Timedelta(minutes=float(self.settings["persistence_and_merge"]["knockon_settle_minutes"]))
        for dev_id, df in frames.items():
            if dev_id not in well_to_comp:
                continue
            mask = np.zeros(len(df), dtype=bool)
            for source in (well_to_comp[dev_id], well_to_poc.get(well_of.get(dev_id, -1))):
                if source not in frames:
                    continue
                other = frames[source]
                stopped = np.array([x in ("DOWN", "IDLE") for x in _str_col(other, "S1")]) | (
                    _bool_col(other, "B1") if source == well_to_comp[dev_id] else np.zeros(len(other), dtype=bool)
                )
                down_times = other.index[stopped]
                if len(down_times) == 0:
                    continue
                # Causal: only stops seen at or before each meter row count.
                pos = np.searchsorted(down_times, df.index, side="right") - 1
                ok = pos >= 0
                mask[ok] |= np.asarray(df.index[ok] - down_times[pos[ok]] <= settle)
            masks[dev_id] = mask
        return masks

    def detect(self, frames: dict[int, pd.DataFrame], devices: pd.DataFrame) -> list[Event]:
        if not self.baselines:
            self.fit(frames, devices)

        dev_meta = {int(r["deviceId"]): r for _, r in devices.iterrows()}
        comp_well_masks = self._build_compressor_well_masks(frames, devices)
        cfg_m = self.settings["persistence_and_merge"]
        gap_min = float(cfg_m["merge_gap_minutes"])

        all_raw: list[dict[str, Any]] = []
        frame_times: dict[int, pd.DatetimeIndex] = {}

        for dev_id, df in sorted(frames.items()):
            if df.empty:
                continue
            frame_times[dev_id] = pd.DatetimeIndex(df.index)
            meta = dev_meta.get(dev_id)
            type_code = str(meta["typeCode"]) if meta is not None else self._infer_type(dev_id)
            base = self.baselines.get(dev_id) or self._fit_one(dev_id, type_code, df)

            dp_events, blocked = self._detect_data_problems(dev_id, type_code, df, base)
            phys_events = self._detect_physics_faults(
                dev_id, type_code, df, base, blocked, comp_well_masks
            )
            all_raw.extend(dp_events)
            all_raw.extend(phys_events)

        # Fleet-wide context check: when many devices raise the same alert within an hour, the later ones are weather.
        fleet_min = int(cfg_m["fleet_decoy_min_devices"])
        det_time = lambda ev: frame_times[ev["deviceId"]][ev["det_idx"]]
        kept: list[dict[str, Any]] = []
        for ev in all_raw:
            if ev["type"] in ("LIQUID_LOADING", "COOLING_FAULT"):
                now = det_time(ev)
                peers = {
                    o["deviceId"] for o in all_raw
                    if o["type"] == ev["type"] and now - pd.Timedelta(hours=1) <= det_time(o) <= now
                }
                if len(peers) >= fleet_min:
                    continue
            kept.append(ev)
        faults = [ev for ev in kept if ev["kind"] == "FAULT"]
        all_raw = [
            ev for ev in kept
            if ev["type"] != "SENSOR_DRIFT"
            or not any(
                f["deviceId"] == ev["deviceId"] and f["det_idx"] <= ev["det_idx"] and f["end_idx"] >= ev["start_idx"]
                for f in faults
            )
        ]

        # Merge fragmented alerts per device/type and report events ending/detected in test window.
        merged_by_dev: list[dict[str, Any]] = []
        by_dev: dict[int, list[dict[str, Any]]] = {}
        for ev in all_raw:
            by_dev.setdefault(ev["deviceId"], []).append(ev)
        for dev_id, items in sorted(by_dev.items()):
            merged_by_dev.extend(_merge_intervals(items, frame_times[dev_id], gap_min))

        events: list[Event] = []
        for idx, item in enumerate(merged_by_dev, start=1):
            dev_id = int(item["deviceId"])
            times = frame_times[dev_id]
            start_ts = times[item["start_idx"]]
            end_ts = times[item["end_idx"]]
            det_ts = times[item["det_idx"]]
            if det_ts < self.test_start_ts:
                continue
            events.append(
                Event(
                    eventId=f"DET-{idx:05d}",
                    deviceId=dev_id,
                    kind=str(item["kind"]),
                    type=str(item["type"]),
                    startTime=start_ts.strftime("%Y-%m-%d %H:%M:%S"),
                    endTime=end_ts.strftime("%Y-%m-%d %H:%M:%S"),
                    detectedAt=det_ts.strftime("%Y-%m-%d %H:%M:%S"),
                    score=float(np.clip(item["score"], 0.0, 1.0)),
                    fields=str(item["fields"]),
                    reason=str(item["reason"]),
                )
            )
        return events

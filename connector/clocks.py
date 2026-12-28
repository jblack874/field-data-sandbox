"""Device clock offset estimation comparing spot (sv) and hourly SCADA channels."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pandas as pd

from connector.topology import FIELD_SPECS_BY_TYPE, infer_type_code

CLOCK_OFFSET_COLUMNS = ["deviceId", "offsetMinutes", "confidence", "status"]


HOUR = 3600


def _hourly_changes(hours: np.ndarray, values: np.ndarray) -> pd.Series:
    """Average by clock hour, then the change from each hour to the next. Hours after a gap are left out."""
    ok = np.isfinite(values)
    if not ok.any():
        return pd.Series(dtype="float64")
    first = hours[ok].min()
    slot = hours[ok] - first
    count = np.bincount(slot)
    with np.errstate(divide="ignore", invalid="ignore"):
        mean = np.bincount(slot, weights=values[ok]) / count  # an empty hour gives a missing value
    change = pd.Series(np.diff(mean), index=np.arange(first + 1, first + len(mean)))
    return change.dropna()


def estimate_clock_offset(
    spot: pd.DataFrame,
    hourly: pd.DataFrame,
    value_columns: list[str],
) -> tuple[int | None, float]:
    """Estimate how many minutes the device clock is ahead of the spot clock, from -120 to +120.

    Spot readings about 15 minutes apart cannot tell nearby offsets apart, so several can fit equally well.
    A whole hour is preferred among those, then the middle one.
    """
    if spot.empty or hourly.empty or "time" not in spot.columns or "time" not in hourly.columns:
        return None, 0.0

    def seconds(times: pd.Series) -> np.ndarray:
        return ((pd.to_datetime(times) - pd.Timestamp(0)) // pd.Timedelta(seconds=1)).to_numpy("int64")

    spot_sec, hourly_hour = seconds(spot["time"]), seconds(hourly["time"]) // HOUR
    fields = []
    for col in value_columns:
        if col not in spot.columns or col not in hourly.columns:
            continue
        target = _hourly_changes(hourly_hour, pd.to_numeric(hourly[col], errors="coerce").to_numpy("float64"))
        spread = float(target.std()) if len(target) > 1 else 0.0
        if spread > 1e-9:
            values = pd.to_numeric(spot[col], errors="coerce").to_numpy("float64")
            fields.append((values, target / spread, spread))  # scaled, so large units do not drown out small ones

    misfit: dict[int, float] = {}
    for offset in range(-120, 121, 5):
        hours = (spot_sec + offset * 60) // HOUR
        squares, shared = [], set()
        for values, target, spread in fields:
            gap = (_hourly_changes(hours, values) / spread - target).dropna()
            squares.append(gap.to_numpy() ** 2)
            shared.update(gap.index)
        if len(shared) >= 48:
            misfit[offset] = float(np.concatenate(squares).mean())
    if not misfit:
        return None, 0.0

    lowest = min(misfit.values())
    tied = [off for off, m in misfit.items() if m <= lowest + 1e-9]
    whole_hours = [off for off in tied if off % 60 == 0]
    best = min(whole_hours, key=abs) if whole_hours else tied[len(tied) // 2]
    far = [m for off, m in misfit.items() if abs(off - best) > 15]
    if not far or lowest >= min(far) * 0.85:
        return None, 0.0
    return best, round(1.0 - lowest / min(far), 4)


def write_clock_offsets(store_dir: str | Path) -> Path:
    """Estimate per-device clock offsets and write store/clock_offsets.csv without shifting store."""
    store_path = Path(store_dir)
    sv_dir = store_path / "sv"
    hourly_dir = store_path / "hourly"

    device_ids: list[int] = []
    if sv_dir.exists():
        for p in sv_dir.glob("*.parquet"):
            if p.stem.isdigit():
                device_ids.append(int(p.stem))
    device_ids = sorted(set(device_ids))

    rows_out: list[dict[str, object]] = []
    for dev_id in device_ids:
        sv_path = sv_dir / f"{dev_id}.parquet"
        hourly_path = hourly_dir / f"{dev_id}.parquet"
        offset_val: object = ""
        confidence = 0.0
        status = "undetermined"

        if sv_path.exists() and hourly_path.exists():
            type_code = infer_type_code(dev_id)
            mean_cols = [s.field_id for s in FIELD_SPECS_BY_TYPE[type_code] if s.agg == "mean"]
            sv_df = pd.read_parquet(sv_path)
            hourly_df = pd.read_parquet(hourly_path)
            est_offset, conf = estimate_clock_offset(sv_df, hourly_df, mean_cols)
            if est_offset is not None:
                offset_val = est_offset
                confidence = conf
                status = "estimated"

        rows_out.append(
            {
                "deviceId": dev_id,
                "offsetMinutes": offset_val,
                "confidence": confidence,
                "status": status,
            }
        )

    out_path = store_path / "clock_offsets.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CLOCK_OFFSET_COLUMNS)
        writer.writeheader()
        writer.writerows(rows_out)
    return out_path

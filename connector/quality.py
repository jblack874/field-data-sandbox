"""Data quality reporting for stored SCADA parquet channels."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pandas as pd

from connector.topology import FIELD_SPECS_BY_TYPE, infer_type_code

QUALITY_COLUMNS = [
    "deviceId",
    "field",
    "rows",
    "percentMissing",
    "longestGapMinutes",
    "longestUnchangedRun",
    "unparsed",
    "min",
    "max",
]


def _load_unparsed_counts(store_dir: Path, channel: str) -> dict[tuple[int, str], int]:
    path = store_dir / f"unparsed_{channel}.csv"
    counts: dict[tuple[int, str], int] = {}
    if not path.exists() or path.stat().st_size == 0:
        return counts
    with path.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            try:
                dev_id = int(row["deviceId"])
            except (KeyError, TypeError, ValueError):
                continue
            field = str(row.get("field", ""))
            key = (dev_id, field)
            counts[key] = counts.get(key, 0) + 1
    return counts


def _longest_gap_minutes(times: pd.Series, valid_mask: pd.Series) -> float:
    valid_times = pd.to_datetime(times.loc[valid_mask]).sort_values()
    if len(valid_times) < 2:
        return 0.0
    diffs = valid_times.diff().dropna()
    if diffs.empty:
        return 0.0
    max_td = diffs.max()
    return float(max_td.total_seconds() / 60.0)


def _longest_unchanged_run(series: pd.Series, valid_mask: pd.Series) -> int:
    vals = series.loc[valid_mask].tolist()
    if not vals:
        return 0
    best = 1
    cur = 1
    prev = vals[0]
    for v in vals[1:]:
        if v == prev:
            cur += 1
            if cur > best:
                best = cur
        else:
            prev = v
            cur = 1
    return best


def write_quality_report(channel: str, store_dir: str | Path) -> Path:
    """Write store/quality_<channel>.csv without modifying stored parquet data."""
    store_path = Path(store_dir)
    chan_dir = store_path / channel
    unparsed_counts = _load_unparsed_counts(store_path, channel)

    rows_out: list[dict[str, object]] = []
    if chan_dir.exists():
        files = sorted(chan_dir.glob("*.parquet"), key=lambda p: int(p.stem) if p.stem.isdigit() else 0)
        for path in files:
            if not path.stem.isdigit():
                continue
            dev_id = int(path.stem)
            type_code = infer_type_code(dev_id)
            specs = FIELD_SPECS_BY_TYPE[type_code]
            df = pd.read_parquet(path)
            n_rows = len(df)
            times = pd.to_datetime(df["time"]) if "time" in df.columns and n_rows > 0 else pd.Series(dtype="datetime64[ns]")

            for spec in specs:
                fid = spec.field_id
                if fid in df.columns and n_rows > 0:
                    col = df[fid]
                    if spec.data_type == "NUMBER":
                        numeric_col = pd.to_numeric(col, errors="coerce")
                        valid_mask = numeric_col.notna() & np.isfinite(numeric_col.to_numpy(dtype="float64", na_value=np.nan))
                        missing_count = int((~valid_mask).sum())
                        pct_missing = (missing_count / n_rows) * 100.0
                        longest_gap = _longest_gap_minutes(times, valid_mask)
                        longest_run = _longest_unchanged_run(numeric_col, valid_mask)
                        if valid_mask.any():
                            valid_vals = numeric_col.loc[valid_mask].astype("float64")
                            min_val: object = float(valid_vals.min())
                            max_val: object = float(valid_vals.max())
                        else:
                            min_val = ""
                            max_val = ""
                    else:
                        valid_mask = col.notna()
                        missing_count = int((~valid_mask).sum())
                        pct_missing = (missing_count / n_rows) * 100.0
                        longest_gap = _longest_gap_minutes(times, valid_mask)
                        longest_run = _longest_unchanged_run(col, valid_mask)
                        min_val = ""
                        max_val = ""
                else:
                    pct_missing = 100.0 if n_rows > 0 else 0.0
                    longest_gap = 0.0
                    longest_run = 0
                    min_val = ""
                    max_val = ""

                rows_out.append(
                    {
                        "deviceId": dev_id,
                        "field": fid,
                        "rows": n_rows,
                        "percentMissing": f"{pct_missing:.4f}",
                        "longestGapMinutes": f"{longest_gap:.2f}",
                        "longestUnchangedRun": longest_run,
                        "unparsed": unparsed_counts.get((dev_id, fid), 0),
                        "min": min_val,
                        "max": max_val,
                    }
                )

    out_path = store_path / f"quality_{channel}.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=QUALITY_COLUMNS)
        writer.writeheader()
        writer.writerows(rows_out)
    return out_path

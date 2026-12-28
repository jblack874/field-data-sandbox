"""Parquet storage, merging, pull logging, and unparsed-value tracking."""

from __future__ import annotations

from collections import defaultdict
import csv
from datetime import datetime, timezone
import math
import os
from pathlib import Path
import tempfile
from typing import Any

import numpy as np
import pandas as pd

from connector.topology import DeviceMeta, FIELD_SPECS_BY_TYPE, field_ids_for_type

PULL_LOG_COLUMNS = [
    "channel",
    "type",
    "start",
    "end",
    "rows",
    "seconds",
    "tries",
    "finishedAt",
]

UNPARSED_COLUMNS = ["deviceId", "field", "time", "raw"]


def _parse_timestamp(value: Any) -> pd.Timestamp:
    if isinstance(value, pd.Timestamp):
        ts = value
    else:
        ts = pd.to_datetime(value, format="%Y-%m-%d %H:%M:%S", errors="raise")
    if ts.tzinfo is not None:
        ts = ts.tz_localize(None)
    return ts


def _parse_number(raw: Any) -> tuple[float | None, bool]:
    """Return (value_or_nan, is_invalid_non_null)."""
    if raw is None:
        return np.nan, False
    if isinstance(raw, bool):
        return np.nan, True
    if isinstance(raw, (int, float)):
        val = float(raw)
        if math.isfinite(val):
            return val, False
        return np.nan, True
    text = str(raw).strip()
    if text == "":
        return np.nan, False
    lower = text.lower()
    if lower in {"nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity", "null", "none"}:
        return np.nan, True
    try:
        val = float(text)
    except ValueError:
        return np.nan, True
    if not math.isfinite(val):
        return np.nan, True
    return val, False


def _parse_bool(raw: Any) -> tuple[bool | pd.NA, bool]:
    if raw is None:
        return pd.NA, False
    if isinstance(raw, bool):
        return raw, False
    text = str(raw).strip().lower()
    if text == "":
        return pd.NA, False
    if text in {"true", "1", "t", "yes"}:
        return True, False
    if text in {"false", "0", "f", "no"}:
        return False, False
    return pd.NA, True


def _parse_string(raw: Any) -> str | pd.NA:
    if raw is None:
        return pd.NA
    text = str(raw)
    if text.strip().lower() in {"null", "none"} and raw is None:
        return pd.NA
    return text


def _empty_device_frame(type_code: str) -> pd.DataFrame:
    specs = FIELD_SPECS_BY_TYPE[type_code]
    data: dict[str, Any] = {"time": pd.Series(dtype="datetime64[ns]")}
    for spec in specs:
        if spec.data_type == "NUMBER":
            data[spec.field_id] = pd.Series(dtype="float64")
        elif spec.data_type == "BOOLEAN":
            data[spec.field_id] = pd.Series(dtype="boolean")
        else:
            data[spec.field_id] = pd.Series(dtype="string")
    return pd.DataFrame(data)


def _normalize_frame_dtypes(df: pd.DataFrame, type_code: str) -> pd.DataFrame:
    field_ids = field_ids_for_type(type_code)
    specs_by_id = {s.field_id: s for s in FIELD_SPECS_BY_TYPE[type_code]}
    out = df.copy()
    if "time" not in out.columns:
        out["time"] = pd.Series(dtype="datetime64[ns]")
    out["time"] = pd.to_datetime(out["time"], errors="raise")
    if getattr(out["time"].dt, "tz", None) is not None:
        out["time"] = out["time"].dt.tz_localize(None)
    for fid in field_ids:
        spec = specs_by_id[fid]
        if fid not in out.columns:
            out[fid] = pd.NA if spec.data_type != "NUMBER" else np.nan
        if spec.data_type == "NUMBER":
            out[fid] = pd.to_numeric(out[fid], errors="coerce").astype("float64")
        elif spec.data_type == "BOOLEAN":
            vals = []
            for v in out[fid].tolist():
                parsed, _ = _parse_bool(v)
                vals.append(parsed)
            out[fid] = pd.Series(vals, dtype="boolean")
        else:
            vals = []
            for v in out[fid].tolist():
                if v is None or pd.isna(v):
                    vals.append(pd.NA)
                else:
                    vals.append(str(v))
            out[fid] = pd.Series(vals, dtype="string")
    ordered_cols = ["time", *field_ids]
    out = out[ordered_cols]
    out = out.sort_values("time", kind="mergesort").drop_duplicates(subset=["time"], keep="last").reset_index(drop=True)
    return out


def rows_to_device_frames(
    rows: list[dict[str, Any]],
    type_code: str,
    channel: str,
) -> tuple[dict[int, pd.DataFrame], list[tuple[int, str, str, str]]]:
    """Convert logQuery rows into per-device DataFrames and collect unparsed numeric values."""
    specs = FIELD_SPECS_BY_TYPE[type_code]
    field_ids = [s.field_id for s in specs]
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    unparsed: list[tuple[int, str, str, str]] = []

    prefix = f"{channel}/"
    for row in rows:
        dev_id = int(row["deviceId"])
        dt_raw = str(row.get("dateTime", ""))
        ts = _parse_timestamp(dt_raw)
        fields_obj = row.get("fields") or {}

        record: dict[str, Any] = {"time": ts}
        for spec in specs:
            fid = spec.field_id
            raw_val = fields_obj.get(f"{prefix}{fid}", fields_obj.get(fid))
            if spec.data_type == "NUMBER":
                num_val, bad = _parse_number(raw_val)
                if bad:
                    unparsed.append((dev_id, fid, dt_raw, "" if raw_val is None else str(raw_val)))
                record[fid] = num_val
            elif spec.data_type == "BOOLEAN":
                b_val, _ = _parse_bool(raw_val)
                record[fid] = b_val
            else:
                record[fid] = _parse_string(raw_val)
        grouped[dev_id].append(record)

    frames: dict[int, pd.DataFrame] = {}
    for dev_id, recs in grouped.items():
        df = pd.DataFrame(recs, columns=["time", *field_ids])
        frames[dev_id] = _normalize_frame_dtypes(df, type_code)
    return frames, unparsed


def _infer_type_code_from_path(path: Path) -> str:
    dev_id = int(path.stem)
    if 10001 <= dev_id <= 10025:
        return "MTR"
    if 20001 <= dev_id <= 20025:
        return "POC"
    if 30001 <= dev_id <= 30003:
        return "CMP"
    raise ValueError(f"Cannot infer device type from parquet path: {path}")


def _atomic_write_parquet(df: pd.DataFrame, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        df.to_parquet(tmp_path, index=False)
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def merge_device_parquet(path: Path, new_frame: pd.DataFrame) -> int:
    """Merge new_frame into parquet file at path; return count of newly added timestamps."""
    path = Path(path)
    type_code = _infer_type_code_from_path(path)
    new_norm = _normalize_frame_dtypes(new_frame, type_code)

    if path.exists():
        old_norm = _normalize_frame_dtypes(pd.read_parquet(path), type_code)
    else:
        old_norm = _empty_device_frame(type_code)

    old_times = set(old_norm["time"].tolist())
    new_times = set(new_norm["time"].tolist())
    added_count = len(new_times - old_times)

    if old_norm.empty:
        merged = new_norm
    elif new_norm.empty:
        merged = old_norm
    else:
        # New values win; where the new value is missing, the stored one stays.
        merged = new_norm.set_index("time").combine_first(old_norm.set_index("time")).reset_index()
        merged = _normalize_frame_dtypes(merged, type_code)

    _atomic_write_parquet(merged, path)
    return added_count


def write_devices_parquet(devices: list[DeviceMeta], store_dir: str | Path) -> Path:
    """Write store/devices.parquet atomically."""
    store_path = Path(store_dir)
    rows = [
        {
            "deviceId": int(d.device_id),
            "name": str(d.name),
            "typeCode": str(d.type_code),
            "well": pd.NA if d.well is None else int(d.well),
            "compressorId": pd.NA if d.compressor_id is None else int(d.compressor_id),
        }
        for d in devices
    ]
    df = pd.DataFrame(rows, columns=["deviceId", "name", "typeCode", "well", "compressorId"])
    if not df.empty:
        df["deviceId"] = df["deviceId"].astype("int64")
        df["name"] = df["name"].astype("string")
        df["typeCode"] = df["typeCode"].astype("string")
        df["well"] = df["well"].astype("Int64")
        df["compressorId"] = df["compressorId"].astype("Int64")
        df = df.sort_values("deviceId").reset_index(drop=True)
    target = store_path / "devices.parquet"
    _atomic_write_parquet(df, target)
    return target


def load_frames(
    channel: str,
    device_ids: list[int] | None,
    start: str | datetime | None,
    end: str | datetime | None,
    store_dir: str | Path = "store",
) -> dict[int, pd.DataFrame]:
    """Load stored channel parquet files filtered to [start, end) without server access."""
    chan_dir = Path(store_dir) / channel
    if not chan_dir.exists():
        return {}

    start_ts = _parse_timestamp(start) if start is not None else None
    end_ts = _parse_timestamp(end) if end is not None else None

    files = sorted(chan_dir.glob("*.parquet"), key=lambda p: int(p.stem) if p.stem.isdigit() else 0)
    requested = set(int(x) for x in device_ids) if device_ids is not None else None

    result: dict[int, pd.DataFrame] = {}
    for path in files:
        if not path.stem.isdigit():
            continue
        dev_id = int(path.stem)
        if requested is not None and dev_id not in requested:
            continue
        df = pd.read_parquet(path)
        if "time" in df.columns and not df.empty:
            t_col = pd.to_datetime(df["time"])
            mask = pd.Series(True, index=df.index)
            if start_ts is not None:
                mask &= t_col >= start_ts
            if end_ts is not None:
                mask &= t_col < end_ts
            df = df.loc[mask].sort_values("time").reset_index(drop=True)
        result[dev_id] = df
    return result


def read_pull_log(store_dir: str | Path) -> list[dict[str, str]]:
    """Read store/pull_log.csv rows as dicts."""
    path = Path(store_dir) / "pull_log.csv"
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return [dict(r) for r in reader]


def append_pull_log(store_dir: str | Path, row: dict[str, Any]) -> Path:
    """Append a chunk pull record to store/pull_log.csv."""
    store_path = Path(store_dir)
    store_path.mkdir(parents=True, exist_ok=True)
    path = store_path / "pull_log.csv"
    write_header = not path.exists() or path.stat().st_size == 0
    record = {col: "" if row.get(col) is None else str(row.get(col)) for col in PULL_LOG_COLUMNS}
    if not record["finishedAt"]:
        record["finishedAt"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=PULL_LOG_COLUMNS)
        if write_header:
            writer.writeheader()
        writer.writerow(record)
    return path


def append_unparsed(
    store_dir: str | Path,
    channel: str,
    items: list[tuple[int, str, str, str]],
) -> Path:
    """Append deduplicated unparsed items to store/unparsed_<channel>.csv."""
    store_path = Path(store_dir)
    store_path.mkdir(parents=True, exist_ok=True)
    path = store_path / f"unparsed_{channel}.csv"

    seen: set[tuple[str, str, str, str]] = set()
    existing_rows: list[dict[str, str]] = []
    if path.exists() and path.stat().st_size > 0:
        with path.open("r", newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            for r in reader:
                key = (
                    str(r.get("deviceId", "")),
                    str(r.get("field", "")),
                    str(r.get("time", "")),
                    str(r.get("raw", "")),
                )
                seen.add(key)
                existing_rows.append({col: str(r.get(col, "")) for col in UNPARSED_COLUMNS})

    added_rows: list[dict[str, str]] = []
    for dev_id, field_id, ts_text, raw_text in items:
        key = (str(dev_id), str(field_id), str(ts_text), str(raw_text))
        if key in seen:
            continue
        seen.add(key)
        added_rows.append(
            {
                "deviceId": key[0],
                "field": key[1],
                "time": key[2],
                "raw": key[3],
            }
        )

    if not path.exists() or path.stat().st_size == 0:
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=UNPARSED_COLUMNS)
            writer.writeheader()
            writer.writerows(added_rows)
    elif added_rows:
        with path.open("a", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=UNPARSED_COLUMNS)
            writer.writerows(added_rows)

    return path

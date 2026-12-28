"""Shared event schema, contract validator, store loader, and Detector base class."""

from __future__ import annotations

import csv
import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

EVENT_COLUMNS: list[str] = [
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
]

ALLOWED_KINDS: set[str] = {"FAULT", "DATA_PROBLEM"}

ALLOWED_TYPES: set[str] = {
    "GAS_INTERFERENCE",
    "PUMP_WEAR",
    "TUBING_LEAK",
    "PARTED_RODS",
    "MOTOR_OVERLOAD",
    "STUCK_VALVE",
    "METER_FREEZE",
    "LIQUID_LOADING",
    "BEARING_WEAR",
    "OIL_PRESSURE_LOSS",
    "COOLING_FAULT",
    "COMPRESSOR_TRIP",
    "FROZEN_VALUE",
    "DROPOUT",
    "SPIKE",
    "SENSOR_DRIFT",
    "UNKNOWN",
}

TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
FIELDS_RE = re.compile(r"^(F[1-8]|S[12]|B1)(;(F[1-8]|S[12]|B1))*$")


@dataclass
class Event:
    eventId: str
    deviceId: int
    kind: str
    type: str
    startTime: str
    endTime: str
    detectedAt: str
    score: float
    fields: str
    reason: str

    def to_row(self) -> dict[str, Any]:
        return {
            "eventId": str(self.eventId),
            "deviceId": int(self.deviceId),
            "kind": str(self.kind),
            "type": str(self.type),
            "startTime": str(self.startTime),
            "endTime": str(self.endTime),
            "detectedAt": str(self.detectedAt),
            "score": round(float(self.score), 4),
            "fields": str(self.fields),
            "reason": str(self.reason).replace("\r", " ").replace("\n", " ").strip(),
        }


def load_settings(settings_path: Path | None = None) -> dict[str, Any]:
    path = settings_path or (Path(__file__).resolve().parent / "settings.json")
    return json.loads(path.read_text(encoding="utf-8"))


def validate_events_dataframe(df: pd.DataFrame) -> list[str]:
    """Validate an events DataFrame against the contract; returns list of 'line N: msg' errors."""
    errors: list[str] = []
    cols = list(df.columns)
    if cols != EVENT_COLUMNS:
        errors.append(f"line 1: expected columns {EVENT_COLUMNS}, got {cols}")
        return errors

    seen_ids: set[str] = set()
    for idx, row in df.iterrows():
        line_no = int(idx) + 2  # header is line 1
        eid = str(row["eventId"] or "").strip()
        if not eid:
            errors.append(f"line {line_no}: eventId is blank")
        elif eid in seen_ids:
            errors.append(f"line {line_no}: duplicate eventId {eid!r}")
        else:
            seen_ids.add(eid)

        try:
            dev_id = int(row["deviceId"])
            if dev_id <= 0:
                errors.append(f"line {line_no}: deviceId must be positive, got {dev_id}")
        except (TypeError, ValueError):
            errors.append(f"line {line_no}: deviceId is not an integer ({row['deviceId']!r})")

        kind = str(row["kind"] or "").strip()
        if kind not in ALLOWED_KINDS:
            errors.append(f"line {line_no}: invalid kind {kind!r}")

        etype = str(row["type"] or "").strip()
        if etype not in ALLOWED_TYPES:
            errors.append(f"line {line_no}: invalid type {etype!r}")

        for col in ("startTime", "endTime", "detectedAt"):
            val = str(row[col] or "").strip()
            if not TS_RE.match(val):
                errors.append(f"line {line_no}: {col} must match yyyy-MM-dd HH:mm:ss, got {val!r}")

        try:
            t_start = pd.to_datetime(row["startTime"], format="%Y-%m-%d %H:%M:%S")
            t_end = pd.to_datetime(row["endTime"], format="%Y-%m-%d %H:%M:%S")
            t_det = pd.to_datetime(row["detectedAt"], format="%Y-%m-%d %H:%M:%S")
            if t_end < t_start:
                errors.append(f"line {line_no}: endTime < startTime")
            if t_det < t_start:
                errors.append(f"line {line_no}: detectedAt < startTime (no-peeking violation)")
        except Exception:
            pass

        try:
            score = float(row["score"])
            if not (np.isfinite(score) and 0.0 <= score <= 1.0):
                errors.append(f"line {line_no}: score out of [0, 1]: {row['score']!r}")
        except (TypeError, ValueError):
            errors.append(f"line {line_no}: score is not numeric ({row['score']!r})")

        fields = str(row["fields"] or "").strip()
        if not fields or not FIELDS_RE.match(fields):
            errors.append(f"line {line_no}: invalid fields list {fields!r}")

        reason = str(row["reason"] or "").strip()
        if not reason or "\n" in reason or "\r" in reason:
            errors.append(f"line {line_no}: reason must be one non-empty line")

    return errors


def validate_and_write_events(events: list[Event], out_csv: Path) -> list[str]:
    """Check every contract rule and write results/events_<run>.csv."""
    rows = [ev.to_row() for ev in events]
    df = pd.DataFrame(rows, columns=EVENT_COLUMNS) if rows else pd.DataFrame(columns=EVENT_COLUMNS)
    errors = validate_events_dataframe(df)
    if errors:
        raise ValueError("Event contract check failed:\n" + "\n".join(errors))

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=EVENT_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
    return errors


def load_devices(store_dir: Path) -> pd.DataFrame:
    dev_path = store_dir / "devices.parquet"
    if not dev_path.exists():
        raise FileNotFoundError(f"Missing store/devices.parquet at {dev_path}")
    df = pd.read_parquet(dev_path)
    df["deviceId"] = df["deviceId"].astype(int)
    return df


def load_store_frames(store_dir: Path, channel: str = "sv") -> dict[int, pd.DataFrame]:
    """Load store/<channel>/<deviceId>.parquet files into {deviceId: DataFrame}."""
    ch_dir = store_dir / channel
    frames: dict[int, pd.DataFrame] = {}
    if not ch_dir.exists():
        return frames
    for p in sorted(ch_dir.glob("*.parquet")):
        try:
            dev_id = int(p.stem)
        except ValueError:
            continue
        df = pd.read_parquet(p)
        if "time" in df.columns:
            df["time"] = pd.to_datetime(df["time"], errors="coerce")
            df = df.dropna(subset=["time"]).sort_values("time").drop_duplicates(subset=["time"], keep="last")
            df = df.set_index("time")
        df.index = pd.DatetimeIndex(df.index)
        frames[dev_id] = df
    return frames


class Detector(ABC):
    """Base class for detection engines."""

    name: str = "base"

    @abstractmethod
    def fit(self, frames: dict[int, pd.DataFrame], devices: pd.DataFrame) -> None:
        """Fit per-device baselines using the fit window only."""

    @abstractmethod
    def detect(self, frames: dict[int, pd.DataFrame], devices: pd.DataFrame) -> list[Event]:
        """Run detection using fit window for warm-up and reporting on test window."""

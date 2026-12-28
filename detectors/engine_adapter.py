"""External detection engine adapter (results/jobs/<run>/ + ENGINE_CMD)."""

from __future__ import annotations

import csv
import json
import os
import shlex
import subprocess
from pathlib import Path
from typing import Any

import pandas as pd

from detectors.base import (
    ALLOWED_KINDS,
    ALLOWED_TYPES,
    EVENT_COLUMNS,
    load_settings,
    validate_events_dataframe,
)

FIELD_CATALOG: dict[str, list[tuple[str, str, str]]] = {
    "MTR": [
        ("F1", "Diff. Pressure", "inH2O"),
        ("F2", "Static Pressure", "PSIA"),
        ("F3", "Flow Temp", "degF"),
        ("F4", "Flow Rate", "MCF/D"),
        ("F5", "Yest. Volume", "MCF"),
        ("F6", "Battery", "V"),
        ("S1", "Flow Status", ""),
        ("B1", "Low Battery Alarm", ""),
    ],
    "POC": [
        ("F1", "Pump Speed", "SPM"),
        ("F2", "Runtime", "%"),
        ("F3", "Peak Rod Load", "lbf"),
        ("F4", "Min Rod Load", "lbf"),
        ("F5", "Pump Fillage", "%"),
        ("F6", "Motor Current", "A"),
        ("F7", "Tubing Pressure", "PSIG"),
        ("F8", "Casing Pressure", "PSIG"),
        ("S1", "Well State", ""),
        ("S2", "Control Mode", ""),
        ("B1", "Load Alarm", ""),
    ],
    "CMP": [
        ("F1", "Suction Pressure", "PSIG"),
        ("F2", "Discharge Pressure", "PSIG"),
        ("F3", "Discharge Temp", "degF"),
        ("F4", "Engine Speed", "RPM"),
        ("F5", "Oil Pressure", "PSIG"),
        ("F6", "Oil Temp", "degF"),
        ("F7", "Coolant Temp", "degF"),
        ("F8", "Frame Vibration", "g"),
        ("S1", "Unit Status", ""),
        ("S2", "Shutdown Code", ""),
        ("B1", "ESD Active", ""),
    ],
}


def prepare_job_folder(
    run: str,
    frames: dict[int, pd.DataFrame],
    devices: pd.DataFrame,
    results_dir: Path,
    settings: dict[str, Any] | None = None,
) -> Path:
    """Create results/jobs/<run>/ with input/, devices.csv, fields.csv, and job.json."""
    cfg = settings or load_settings()
    job_dir = results_dir / "jobs" / run
    input_dir = job_dir / "input"
    input_dir.mkdir(parents=True, exist_ok=True)

    devices.to_csv(job_dir / "devices.csv", index=False)

    field_rows: list[dict[str, str]] = []
    for type_code, entries in FIELD_CATALOG.items():
        for fid, title, unit in entries:
            field_rows.append({"typeCode": type_code, "field": fid, "title": title, "unit": unit})
    pd.DataFrame(field_rows).to_csv(job_dir / "fields.csv", index=False)

    for dev_id, df in sorted(frames.items()):
        out_df = df.copy()
        if isinstance(out_df.index, pd.DatetimeIndex):
            out_df.insert(0, "time", out_df.index.strftime("%Y-%m-%d %H:%M:%S"))
        out_df.to_csv(input_dir / f"{dev_id}.csv", index=False)

    job_meta = {
        "run": run,
        "fit_window": {
            "start": cfg["windows"]["fit_start"],
            "end": cfg["windows"]["fit_end"],
        },
        "test_window": {
            "start": cfg["windows"]["test_start"],
            "end": cfg["windows"]["test_end"],
        },
        "event_columns": EVENT_COLUMNS,
        "kinds": sorted(ALLOWED_KINDS),
        "type_codes": sorted(ALLOWED_TYPES),
    }
    (job_dir / "job.json").write_text(json.dumps(job_meta, indent=2), encoding="utf-8")
    return job_dir


def run_external_engine(
    run: str,
    frames: dict[int, pd.DataFrame],
    devices: pd.DataFrame,
    results_dir: Path,
    engine_cmd: str | None = None,
    timeout_sec: float | None = None,
) -> Path:
    """Prepare job folder, execute ENGINE_CMD without shell, validate and save output."""
    cfg = load_settings()
    cmd_str = (engine_cmd if engine_cmd is not None else os.environ.get("ENGINE_CMD", "")).strip()
    if not cmd_str:
        raise ValueError("ENGINE_CMD environment variable is not set.")

    job_dir = prepare_job_folder(run, frames, devices, results_dir, settings=cfg)
    args = shlex.split(cmd_str, posix=(os.name != "nt"))
    if os.name == "nt":  # Windows splitting keeps the quotes, and a quoted path will not start
        args = [x.strip('"') for x in args]
    args.append(str(job_dir))

    limit = float(timeout_sec if timeout_sec is not None else cfg["engine_adapter"]["timeout_sec"])
    proc = subprocess.run(
        args,
        shell=False,
        capture_output=True,
        text=True,
        timeout=limit,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"External engine failed (exit {proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
        )
    return check_job_output(run, results_dir)


def check_job_output(run: str, results_dir: Path) -> Path:
    """Validate results/jobs/<run>/events.csv and write results/events_<run>.csv."""
    job_dir = results_dir / "jobs" / run
    events_csv = job_dir / "events.csv"
    if not events_csv.exists():
        raise FileNotFoundError(f"Missing engine output: {events_csv}")

    with events_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        fieldnames = reader.fieldnames or []
        if fieldnames != EVENT_COLUMNS:
            raise ValueError(
                f"line 1: expected columns {EVENT_COLUMNS}, got {fieldnames}"
            )
        rows = list(reader)

    df = pd.DataFrame(rows, columns=EVENT_COLUMNS) if rows else pd.DataFrame(columns=EVENT_COLUMNS)
    errors = validate_events_dataframe(df)
    if errors:
        raise ValueError("Engine output failed contract checks:\n" + "\n".join(errors))

    out_path = results_dir / f"events_{run}.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=EVENT_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r.get(k, "") for k in EVENT_COLUMNS})
    return out_path


EXAMPLE_ENGINE_CODE = '''import csv, json, sys
from pathlib import Path
job = Path(sys.argv[-1])
meta = json.loads((job / "job.json").read_text(encoding="utf-8"))
devices = list(csv.DictReader((job / "devices.csv").open(encoding="utf-8")))
rows = []
for idx, dev in enumerate(devices[:1], start=1):
    csv_path = job / "input" / f"{dev['deviceId']}.csv"
    if not csv_path.exists():
        continue
    recs = list(csv.DictReader(csv_path.open(encoding="utf-8")))
    if not recs:
        continue
    last_t = recs[-1]["time"]
    rows.append({
        "eventId": f"ENG-{idx:05d}", "deviceId": dev["deviceId"], "kind": "DATA_PROBLEM",
        "type": "UNKNOWN", "startTime": last_t, "endTime": last_t, "detectedAt": last_t,
        "score": "0.10", "fields": "F1", "reason": f"Example engine heartbeat check at {last_t}.",
    })
cols = meta["event_columns"]
with (job / "events.csv").open("w", encoding="utf-8", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\\n")
    w.writeheader()
    w.writerows(rows)
'''


def write_example_engine(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(EXAMPLE_ENGINE_CODE.strip() + "\n", encoding="utf-8")
    return path


__all__ = [
    "EXAMPLE_ENGINE_CODE",
    "FIELD_CATALOG",
    "check_job_output",
    "prepare_job_folder",
    "run_external_engine",
    "write_example_engine",
]

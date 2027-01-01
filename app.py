"""Field Data Sandbox: synthetic SCADA history behind a zdSCADA-shaped API.

Matches the documented calls: POST /zdapi/auth/login, POST /zdapi/log/logQuery,
GET /zdapi/search/device, plus helper routes /tags, /sandbox/runs, and
/sandbox/events. Lines marked ASSUMED are not covered by the API doc.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import mimetypes
import os
import random
import re
import secrets
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from calc.api import make_router
from calc.data import Field
from calc.storage import Storage

# Windows can have the wrong type registered for these, and browsers then refuse them.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
RESULTS = ROOT / "results"
USERDATA = ROOT / "userdata"  # saved calculations and layouts, never committed
ANSWER_KEY = ROOT / "answer_key"

USER = os.getenv("SANDBOX_USER", "demo")
PASS = os.getenv("SANDBOX_PASS", "demo")
COMPANY = os.getenv("SANDBOX_COMPANY", "000")
TOKEN_TTL = int(os.getenv("TOKEN_TTL_SEC", "3600"))          # ASSUMED
RATE = int(os.getenv("RATE_PER_MIN", "0"))                   # ASSUMED, 0 = off
MAX_ROWS = int(os.getenv("MAX_ROWS", "500000"))              # ASSUMED
LATENCY_MS = int(os.getenv("LATENCY_MS", "0"))               # ASSUMED trouble mode
ERROR_RATE = float(os.getenv("ERROR_RATE", "0.0"))           # ASSUMED trouble mode
TROUBLE_SEED = os.getenv("TROUBLE_SEED", "")                 # ASSUMED trouble mode
CONTRACT_HOUR = int(os.getenv("CONTRACT_HOUR", "9"))         # ASSUMED contract day start

if not (0 <= CONTRACT_HOUR <= 23):
    raise ValueError(f"CONTRACT_HOUR must be in 0..23, got {CONTRACT_HOUR}")
if not (0.0 <= ERROR_RATE <= 1.0):
    raise ValueError(f"ERROR_RATE must be in 0..1, got {ERROR_RATE}")

FMT = "%Y-%m-%d %H:%M:%S"
RUN_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")

TAGS = json.loads((ROOT / "config/tags.json").read_text(encoding="utf-8"))
DEVICES = json.loads((ROOT / "config/devices.json").read_text(encoding="utf-8"))
FIELDS: dict[str, dict[str, dict[str, Any]]] = {
    t: {f["id"]: f for f in v["fields"]} for t, v in TAGS.items()
}
CHANNELS = {"sv": None, "hourly": "h", "daily": "D"}

tokens: dict[str, float] = {}
hits: dict[str, list[float]] = {}
_rng = random.Random(int(TROUBLE_SEED)) if TROUBLE_SEED.strip() else random.Random()

app = FastAPI(title="Field Data Sandbox (synthetic data)")


def _data_dir() -> Path:
    return DATA


def _results_dir() -> Path:
    return RESULTS


def check(company: str, auth: str | None) -> str:
    tok = (auth or "").removeprefix("Bearer ").strip()
    now = time.time()
    if not tok or tokens.get(tok, 0.0) < now:
        raise HTTPException(401, "Invalid or expired token")        # ASSUMED code
    if company != COMPANY:
        raise HTTPException(403, "Unknown companyId")               # ASSUMED code
    if RATE > 0:
        recent = [t for t in hits.get(tok, []) if t > now - 60.0]
        if len(recent) >= RATE:
            retry_after = max(1, int(60.0 - (now - recent[0])) + 1)  # ASSUMED
            raise HTTPException(
                429,
                "Rate limit exceeded",                              # ASSUMED code
                headers={"Retry-After": str(retry_after)},
            )
        recent.append(now)
        hits[tok] = recent
    return tok


def _validate_run_name(run: str) -> str:
    if not run or not RUN_NAME_RE.match(run):
        raise HTTPException(400, "Invalid run name")                 # ASSUMED code
    return run


def resample(df: pd.DataFrame, rule: str, type_code: str) -> pd.DataFrame:
    if df.empty:
        return df
    aggs = {c: FIELDS[type_code][c]["agg"] for c in df.columns if c in FIELDS[type_code]}
    if not aggs:
        return df.iloc[0:0]
    return df.resample(rule).agg(aggs).dropna(how="all")


def _contract_day_anchor(ts: pd.Timestamp, contract_hour: int) -> pd.Timestamp:
    """Return the start of the contract day containing ts (ASSUMED boundary)."""
    anchor = ts.normalize() + pd.Timedelta(hours=contract_hour)
    if ts < anchor:
        anchor -= pd.Timedelta(days=1)
    return anchor


def resample_contract_day(df: pd.DataFrame, type_code: str, contract_hour: int) -> pd.DataFrame:
    """Aggregate rows into contract days starting at CONTRACT_HOUR (ASSUMED)."""
    if df.empty:
        return df
    aggs = {c: FIELDS[type_code][c]["agg"] for c in df.columns if c in FIELDS[type_code]}
    if not aggs:
        return df.iloc[0:0]
    shifted = df.copy()
    shifted.index = shifted.index - pd.Timedelta(hours=contract_hour)
    grouped = shifted.resample("D").agg(aggs).dropna(how="all")
    grouped.index = grouped.index + pd.Timedelta(hours=contract_hour)
    return grouped


@lru_cache(maxsize=64)
def load(data_dir_str: str, device_id: int, type_code: str, offset: int, mtime: float) -> pd.DataFrame:
    """Read one device's spot file. dateTime is Central time."""
    path = Path(data_dir_str) / f"{device_id}.csv"
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    df.index = pd.to_datetime(df.pop("dateTime"), format=FMT)
    keep_cols = [c for c in df.columns if c in FIELDS[type_code]]
    df = df[keep_cols].sort_index()
    for c in df.columns:
        dtype = FIELDS[type_code][c]["dataType"]
        if dtype == "NUMBER":
            df[c] = pd.to_numeric(df[c], errors="coerce")
        elif dtype == "BOOLEAN":
            # Keep booleans as nullable booleans / lowercase strings downstream.
            cleaned = df[c].str.strip().str.lower()
            df[c] = cleaned.map({"true": True, "false": False}).astype("boolean")
        else:
            df[c] = df[c].replace("", None)
    return df


def channel(dev: dict[str, Any], ch: str) -> pd.DataFrame | None:
    data_dir = _data_dir()
    path = data_dir / f"{dev['id']}.csv"
    if not path.exists():
        return None
    mtime = path.stat().st_mtime
    df = load(str(data_dir), int(dev["id"]), dev["typeCode"], int(dev["rtuOffsetMin"]), mtime)
    if ch == "sv":
        return df
    # Archive channels are stamped with the RTU's own clock, per the doc.
    shifted = df.copy()
    shifted.index = shifted.index + pd.Timedelta(minutes=int(dev["rtuOffsetMin"]))
    if ch == "hourly":
        return resample(shifted, "h", dev["typeCode"])
    if ch == "daily":
        return resample_contract_day(shifted, dev["typeCode"], CONTRACT_HOUR)
    return None


def text(v: Any) -> str | None:
    if v is None or (isinstance(v, float) and np.isnan(v)) or pd.isna(v):
        return None
    if isinstance(v, (bool, np.bool_)):
        return "true" if bool(v) else "false"
    if isinstance(v, (float, np.floating)):
        return f"{float(v):.3f}".rstrip("0").rstrip(".") or "0"
    return str(v)


async def _apply_trouble_mode(is_log_query: bool) -> None:
    if LATENCY_MS > 0:
        await asyncio.sleep(LATENCY_MS / 1000.0)
    if is_log_query and ERROR_RATE > 0.0:
        if _rng.random() < ERROR_RATE:
            raise HTTPException(503, "Simulated service unavailable")  # ASSUMED


@app.middleware("http")
async def request_log_and_guards(request: Request, call_next):
    path = request.url.path
    # Explicitly block any attempt to reach answer_key/ even if mounted later.
    if "answer_key" in Path(path).parts:
        return JSONResponse({"detail": "Forbidden"}, status_code=403)

    start_ns = time.perf_counter_ns()
    row_count = 0
    status = 500
    try:
        response = await call_next(request)
        header_rows = response.headers.get("X-Row-Count")
        if header_rows is not None and header_rows.isdigit():
            row_count = int(header_rows)
        status = response.status_code
        return response
    except HTTPException as exc:
        status = exc.status_code
        raise
    finally:
        elapsed_ms = (time.perf_counter_ns() - start_ns) / 1_000_000.0
        # Never log query strings (login carries password in URL), auth headers, or bodies.
        print(f"{request.method} {path} {status} {row_count} {elapsed_ms:.1f}", flush=True)


@app.post("/zdapi/auth/login")
def login(username: str, password: str, companyId: str):
    if LATENCY_MS > 0:
        time.sleep(LATENCY_MS / 1000.0)
    ok = (
        secrets.compare_digest(username.encode("utf-8"), USER.encode("utf-8"))
        and secrets.compare_digest(password.encode("utf-8"), PASS.encode("utf-8"))
    )
    if not ok or companyId != COMPANY:
        raise HTTPException(401, "Bad credentials")                 # ASSUMED code
    now = time.time()
    for t in [t for t, exp in tokens.items() if exp < now]:
        tokens.pop(t, None)
        hits.pop(t, None)
    tok = secrets.token_urlsafe(32)
    tokens[tok] = now + TOKEN_TTL
    return {"token": tok}


@app.get("/zdapi/search/device")
def devices(companyId: str, authorization: str = Header(None)):
    check(companyId, authorization)
    if LATENCY_MS > 0:
        time.sleep(LATENCY_MS / 1000.0)
    return {
        "devices": [
            {
                "id": str(d["id"]),
                "name": d["name"],
                "type": TAGS[d["typeCode"]]["label"],
                "ipAddress": "",
                "port": "",
                "driverName": "SYNTHETIC",
                "model": "",
                "dateCreated": "2026-01-01 00:00:00",
                "lastUpdated": "2026-01-01 00:00:00",
                "attributes": [],
            }
            for d in DEVICES
        ]
    }


def _execute_log_query_sync(body: dict[str, Any], export_type: str) -> tuple[str, Any, int]:
    """Run query filtering, resampling, and serialization off the event loop."""
    try:
        sel = body["deviceSelection"]
        win = body["window"]
        fields = [
            {
                "path": f["path"],
                "dataType": f.get("dataType") or "NUMBER",
                "title": f.get("title") or f["path"],
            }
            for f in body["fields"]
        ]
        options = body.get("options") or {}
        norm = options.get("normalize")
        latest = bool(win.get("latestValues"))
        picks = [k for k in ("all", "groupIds", "deviceIds") if sel.get(k)]
        if len(picks) != 1:
            raise ValueError("set exactly one of all, groupIds, deviceIds")
        has_window = bool(win.get("startDate") and win.get("endDate"))
        if latest == has_window:
            raise ValueError("set either startDate+endDate or latestValues")
        if not latest:
            start = pd.to_datetime(win["startDate"], format=FMT)
            end = pd.to_datetime(win["endDate"], format=FMT)
        else:
            start = None
            end = None
        if norm not in (None, "HOURLY", "DAILY"):
            raise ValueError("normalize must be HOURLY or DAILY")
        if export_type not in ("JSON", "CSV", "PARQUET"):
            raise ValueError("exportType must be JSON, CSV or PARQUET")
        if not fields:
            raise ValueError("fields is empty")
        if len({f["title"] for f in fields}) != len(fields) or len({f["path"] for f in fields}) != len(fields):
            raise ValueError("field paths and titles must be unique")

        types = sel.get("deviceTypesFilter") or body.get("deviceTypesFilter")
        pick = picks[0]
        group_set = set(sel["groupIds"]) if pick == "groupIds" else set()
        dev_set = set(sel["deviceIds"]) if pick == "deviceIds" else set()
        type_set = set(types) if types else None

        chosen = [
            d
            for d in DEVICES
            if (
                (pick == "all")
                or (pick == "groupIds" and d["groupId"] in group_set)
                or (pick == "deviceIds" and d["id"] in dev_set)
            )
            and (type_set is None or d["typeCode"] in type_set)
        ]
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise HTTPException(400, f"Bad request: {exc}")              # ASSUMED code

    json_rows: list[dict[str, Any]] = []
    flat_chunks: list[pd.DataFrame] = []
    warnings: list[str] = []
    seen_paths: set[str] = set()
    total_rows = 0

    field_paths = [f["path"] for f in fields]
    field_titles = [f["title"] for f in fields]
    ch_order = list(dict.fromkeys(p.split("/")[0] for p in field_paths))

    for d in chosen:
        parts: list[pd.DataFrame] = []
        for ch in ch_order:
            if ch not in CHANNELS:
                continue
            ids = [p.split("/", 1)[1] for p in field_paths if p.startswith(ch + "/")]
            df = channel(d, ch)
            if df is None:
                warnings.append(f"No data file for device {d['id']}")
                parts = []
                break
            present = [i for i in ids if i in df.columns]
            df = df[present]
            seen_paths |= {f"{ch}/{c}" for c in df.columns}
            if df.shape[1] == 0:
                continue
            if latest:
                df = df.tail(1)
            else:
                df = df[(df.index >= start) & (df.index < end)]       # ASSUMED end-exclusive
            if norm == "HOURLY":
                df = resample(df, "h", d["typeCode"])
            elif norm == "DAILY":
                # Keep normalize=DAILY on calendar days (ASSUMED).
                df = resample(df, "D", d["typeCode"])
            parts.append(df.add_prefix(ch + "/"))

        if not parts:
            continue

        out = pd.concat(parts, axis=1).sort_index()
        if out.empty:
            continue

        total_rows += len(out)
        if total_rows > MAX_ROWS:
            raise HTTPException(413, f"Over {MAX_ROWS} rows, narrow the window")  # ASSUMED

        ts_strings = out.index.strftime(FMT)
        cols = list(out.columns)

        if export_type == "JSON":
            # Build dicts using column-wise formatted arrays to reduce overhead.
            formatted_cols = {c: [text(v) for v in out[c].tolist()] for c in cols}
            dev_id = int(d["id"])
            for i, ts in enumerate(ts_strings):
                row_fields = {c: formatted_cols[c][i] for c in cols}
                json_rows.append({"deviceId": dev_id, "dateTime": ts, "fields": row_fields})
        else:
            # Build flat DataFrame directly without intermediate row dicts.
            chunk_data: dict[str, Any] = {
                "deviceId": np.full(len(out), int(d["id"]), dtype=np.int64),
                "dateTime": list(ts_strings),
            }
            for path, title in zip(field_paths, field_titles):
                if path in out.columns:
                    chunk_data[title] = [text(v) for v in out[path].tolist()]
                else:
                    chunk_data[title] = [None] * len(out)
            flat_chunks.append(pd.DataFrame(chunk_data))

    warnings.extend(
        f"Field {p} not found on selected devices" for p in field_paths if p not in seen_paths
    )

    if export_type == "JSON":
        payload = {"rows": json_rows, "fields": fields, "warnings": warnings}
        return "JSON", payload, total_rows

    if flat_chunks:
        flat = pd.concat(flat_chunks, ignore_index=True)
    else:
        flat = pd.DataFrame(columns=["deviceId", "dateTime"] + field_titles)

    if export_type == "CSV":
        return "CSV", flat.to_csv(index=False), total_rows

    buf = io.BytesIO()
    flat.to_parquet(buf, index=False)
    return "PARQUET", buf.getvalue(), total_rows


@app.post("/zdapi/log/logQuery")
@app.post("/zdapi/log/logquery", include_in_schema=False)
async def log_query(
    request: Request,
    companyId: str,
    exportType: str = "JSON",
    authorization: str = Header(None),
):
    check(companyId, authorization)
    await _apply_trouble_mode(is_log_query=True)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("body must be a JSON object")
    except Exception as exc:
        raise HTTPException(400, f"Bad request: {exc}")              # ASSUMED code

    kind, payload, row_count = await asyncio.to_thread(
        _execute_log_query_sync, body, exportType
    )
    headers = {"X-Row-Count": str(row_count)}
    if kind == "JSON":
        return JSONResponse(payload, headers=headers)
    if kind == "CSV":
        return Response(payload, media_type="text/csv", headers=headers)
    return Response(payload, media_type="application/octet-stream", headers=headers)


@app.get("/tags")
def tags():
    return TAGS


@app.get("/sandbox/runs")
def sandbox_runs(companyId: str, authorization: str = Header(None)):
    check(companyId, authorization)
    results_dir = _results_dir()
    runs: list[str] = []
    if results_dir.exists():
        for path in sorted(results_dir.glob("events_*.csv")):
            name = path.stem.removeprefix("events_")
            if RUN_NAME_RE.match(name):
                runs.append(name)
    return {"runs": runs}


@app.get("/sandbox/events")
def sandbox_events(run: str = "baseline", companyId: str = COMPANY, authorization: str = Header(None)):
    check(companyId, authorization)
    safe_run = _validate_run_name(run)
    results_dir = _results_dir().resolve()
    target = (results_dir / f"events_{safe_run}.csv").resolve()
    if target.parent != results_dir or not target.exists():
        raise HTTPException(404, f"Run not found: {safe_run}")       # ASSUMED code

    events: list[dict[str, Any]] = []
    with target.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            ev: dict[str, Any] = dict(row)
            if "deviceId" in ev and ev["deviceId"] != "":
                try:
                    ev["deviceId"] = int(ev["deviceId"])
                except ValueError:
                    pass
            if "score" in ev and ev["score"] != "":
                try:
                    ev["score"] = float(ev["score"])
                except ValueError:
                    pass
            events.append(ev)
    return {"events": events}


@app.get("/workbench")
def workbench():
    return FileResponse(ROOT / "static/workbench.html")


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
from calc.testbench import attach
field = attach(Field(DEVICES, TAGS, lambda device: channel(device, "sv")))
from calc.templates import catalog
catalog()  # build the shared tooltip pictures once
app.include_router(make_router(
    lambda company, auth: check(company, auth),
    field,
    lambda: Storage(USERDATA / "workbench.db"),
))


@app.get("/")
def home():
    return FileResponse(ROOT / "static/index.html")
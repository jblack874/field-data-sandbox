"""Signed server-sent events. Replay uses exactly the same slots and nulls as /series."""
from __future__ import annotations

from asyncio import sleep
import json
import sqlite3
import os
from pathlib import Path
import time

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from calc.data import WellData
from calc.engine import plain
from calc.values import CalcError, STEP
from db.store import QueryError, Store

GRID = STEP * 1000
QUIET = 15


def event(name, body, event_id=None):
    """Only a reading advances the browser's resume point."""
    prefix = "" if event_id is None else f"id: {event_id}\n"
    payload = json.dumps(body, separators=(",", ":"), allow_nan=False)
    return f"{prefix}event: {name}\ndata: {payload}\n\n"


def tag_names(tags):
    names = [s.strip() for s in tags.split(",")]
    if not all(names) or len(names) > 44 or len(set(names)) != len(names):
        raise HTTPException(422, "Choose 1 to 44 different tags, separated by commas.")
    return names


async def replay(data, readings, speed, last_event_id):
    start = data.start * 1000
    yield event("hello", {"start": start, "step": GRID, "speed": speed})
    first = 0 if last_event_id is None else max(0, (last_event_id - start) // GRID + 1)
    for i in range(first, data.n):
        stamp = start + GRID * i
        if i > first:
            remaining = STEP / speed
            while remaining > QUIET:
                await sleep(QUIET)
                remaining -= QUIET
                yield event("quiet", {"time": stamp - round(remaining * speed * 1000)})
            await sleep(remaining)
        values = {name: series[i] for name, series in readings.items()}
        yield event("reading", {"time": stamp, "values": values}, stamp)


def stream(field, well, tags, speed, last_event_id, folder):
    """Validate before sending headers, so bad input gets a readable HTTP response."""
    names = tag_names(tags)
    try:
        data = WellData(field, well)
        readings = {}
        for name in names:
            value = data.alias(name)
            if value is None:
                raise HTTPException(422, f"No measurement called {name}.")
            readings[name] = plain(value)
    except CalcError as exc:
        raise HTTPException(422, exc.message) from None
    return StreamingResponse(replay(data, readings, speed, last_event_id), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def health(field, folder):
    """Report when each local check ran. Sample timestamps do not measure server lag."""
    now = int(time.time() * 1000)
    services = []

    def add(name, status, note):
        ok = status == "ok"
        services.append(dict(name=name, status=status, last_seen=now if ok else None,
                             lag_seconds=0 if ok else None, note=note))

    add("API", "ok", "The signed request reached the local server.")
    count = field.bench()[1]["count"]
    if count:
        add("Replay", "ok", f"{count:,} synthetic time slots are available.")
    else:
        add("Replay", "stopped", "No sample readings are loaded.")
    try:
        stats = Store(folder / "beta.db").query("Q18")
        rows = next((s["row_count"] for s in stats if s["name"] == "raw_reading"), 0)
        if rows:
            add("SQLite", "ok", f"{rows:,} readings at the last load.")
        else:
            add("SQLite", "stopped", "The Beta tables have no recorded load.")
    except QueryError:
        add("SQLite", "stopped", "Run the Beta loader to prepare the tables.")
    try:
        from live.store import Reader
        with Reader(live_path(folder)) as reader:
            seen = reader.latest()
        age = max(0,(now-seen)/1000)
        services.append(dict(name="Worker", status="ok" if age<10 else "late" if age<60 else "stopped",
                             last_seen=seen,lag_seconds=round(age,3),note="Live simulation watermark in UTC."))
    except (OSError, RuntimeError, TypeError, sqlite3.Error):
        add("Worker","stopped","Start the local worker with start_beta.py.")
    for name in ("Redpanda","Redis"):
        add(name,"draft","Optional adapter. No outside service has been verified.")
    return {"services": services}

def live_path(folder):
    return Path(os.environ.get("BETA_LIVE_DB") or folder / "live.db")


def worker_stream(field, well, tags, last_event_id, folder, *, stopping=None):
    from live.store import Reader
    from live.generator import STREAMS
    names=tag_names(tags)
    selected={}
    for name in names:
        target=field.names.get(name)
        if not target:
            raise HTTPException(422,"Choose a field or test bench tag for worker mode.")
        kind,field_id=target.split(".")
        key=str(field.device_for(kind,well))+"."+field_id
        if key not in STREAMS:
            raise HTTPException(422,f"{name} has no live readings.")
        selected.setdefault(key,[]).append(name)
    path=live_path(folder)
    try:
        with Reader(path) as reader:
            latest=reader.latest()
    except (OSError,sqlite3.Error):
        raise HTTPException(503,"The live worker has not started.") from None
    async def send():
        after=latest-10001 if last_event_id is None else last_event_id
        yield event("hello",dict(start=latest,step=1000,speed=1,mode="worker"))
        quiet=time.monotonic()
        while stopping is None or not stopping.is_set():
            with Reader(path) as reader:
                frames=reader.frames(selected,after)
            for row in frames:
                if stopping is not None and stopping.is_set():
                    return
                after=row["time"]
                row["values"]={n:v for key,v in row["values"].items() for n in selected[key]}
                yield event("reading",row,after)
                quiet=time.monotonic()
            if time.monotonic()-quiet>=15:
                yield event("quiet",{"time":after})
                quiet=time.monotonic()
            await sleep(.1 if frames else .25)
    return StreamingResponse(send(),media_type="text/event-stream",headers={"Cache-Control":"no-cache"})

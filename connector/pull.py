"""Chunked historical SCADA puller with idempotent resume and split-on-413."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import time
from typing import Any

from connector.client import CallStats, ChunkTooLargeError, ZdScadaClient
from connector.store import (
    append_pull_log,
    append_unparsed,
    merge_device_parquet,
    read_pull_log,
    rows_to_device_frames,
    write_devices_parquet,
)
from connector.topology import TYPE_ORDER, VALID_CHANNELS, build_device_meta, query_fields_for_type

EPOCH_START = datetime(2026, 6, 1, 0, 0, 0)
FMT = "%Y-%m-%d %H:%M:%S"


def _parse_dt(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    return datetime.strptime(value, FMT)


def compute_chunk_windows(
    start: str | datetime,
    end: str | datetime,
    chunk_days: int = 7,
) -> list[tuple[datetime, datetime]]:
    """Compute fixed chunk_days windows anchored at 2026-06-01 00:00:00, clipped to [start, end)."""
    if chunk_days <= 0:
        raise ValueError("chunk_days must be positive")
    start_dt = _parse_dt(start)
    end_dt = _parse_dt(end)
    if end_dt <= start_dt:
        return []

    step = timedelta(days=chunk_days)
    cur = EPOCH_START + ((start_dt - EPOCH_START) // step) * step  # also right for dates before the anchor

    windows: list[tuple[datetime, datetime]] = []
    while cur < end_dt:
        nxt = cur + step
        win_start = max(cur, start_dt)
        win_end = min(nxt, end_dt)
        if win_end > win_start:
            windows.append((win_start, win_end))
        cur = nxt
    return windows


def _is_covered_by_log(
    logs: list[dict[str, str]],
    channel: str,
    type_code: str,
    win_start: datetime,
    win_end: datetime,
) -> bool:
    for entry in logs:
        if entry.get("channel") != channel or entry.get("type") != type_code:
            continue
        try:
            logged_start = _parse_dt(entry["start"])
            logged_end = _parse_dt(entry["end"])
        except Exception:
            continue
        if logged_start <= win_start and logged_end >= win_end:
            return True
    return False


def _fetch_window_rows(
    client: ZdScadaClient,
    channel: str,
    type_code: str,
    win_start: datetime,
    win_end: datetime,
    stats: CallStats,
    warnings: list[Any],
) -> list[dict[str, Any]]:
    body: dict[str, Any] = {
        "deviceSelection": {"all": True, "deviceTypesFilter": [type_code]},
        "window": {
            "startDate": win_start.strftime(FMT),
            "endDate": win_end.strftime(FMT),
        },
        "fields": query_fields_for_type(type_code, channel),
    }
    # No options.normalize here. The hourly and daily channels are already bucketed on the device's own clock,
    # and normalizing them again would move daily rows from the 09:00 contract day to midnight.
    try:
        payload = client.log_query(body, export_type="JSON", stats=stats)
    except ChunkTooLargeError:
        span = win_end - win_start
        if span <= timedelta(hours=1):
            raise ChunkTooLargeError(
                f"Chunk still too large at <=1h for {channel}/{type_code} "
                f"[{win_start.strftime(FMT)}, {win_end.strftime(FMT)})",
                status_code=413,
            ) from None
        mid = win_start + span / 2
        if mid <= win_start or mid >= win_end:
            raise
        left = _fetch_window_rows(client, channel, type_code, win_start, mid, stats, warnings)
        right = _fetch_window_rows(client, channel, type_code, mid, win_end, stats, warnings)
        return [*left, *right]

    reply_warnings = payload.get("warnings")
    if isinstance(reply_warnings, list):
        warnings.extend(reply_warnings)
    rows = payload.get("rows")
    if not isinstance(rows, list):
        return []
    return rows


def pull(
    client: ZdScadaClient,
    channel: str,
    start: str,
    end: str,
    store_dir: str | Path,
    force: bool = False,
    chunk_days: int = 7,
) -> dict[str, Any]:
    """Pull SCADA history for a channel across all device types with idempotent chunk resume."""
    if channel not in VALID_CHANNELS:
        raise ValueError(f"Unsupported channel: {channel}")

    if _parse_dt(end) <= _parse_dt(start):
        raise ValueError("end must be after start")

    raw_devices = client.list_devices()
    devices_meta = [build_device_meta(d) for d in raw_devices]
    write_devices_parquet(devices_meta, store_dir)

    by_type: dict[str, list[int]] = {t: [] for t in TYPE_ORDER}
    for d in devices_meta:
        by_type.setdefault(d.type_code, []).append(d.device_id)

    windows = compute_chunk_windows(start, end, chunk_days=chunk_days)
    existing_logs = [] if force else read_pull_log(store_dir)

    chunks_done = 0
    chunks_skipped = 0
    rows_received = 0
    rows_added = 0
    all_unparsed: list[tuple[int, str, str, str]] = []
    warnings: list[Any] = []

    chan_dir = Path(store_dir) / channel
    chan_dir.mkdir(parents=True, exist_ok=True)

    for type_code in TYPE_ORDER:
        if not by_type.get(type_code):
            continue
        for win_start, win_end in windows:
            if not force and _is_covered_by_log(existing_logs, channel, type_code, win_start, win_end):
                chunks_skipped += 1
                continue

            t0 = time.monotonic()
            stats = CallStats()
            rows = _fetch_window_rows(client, channel, type_code, win_start, win_end, stats, warnings)
            rows_received += len(rows)

            frames, unparsed = rows_to_device_frames(rows, type_code, channel)
            chunk_added = 0
            for dev_id, frame in frames.items():
                target = chan_dir / f"{dev_id}.parquet"
                chunk_added += merge_device_parquet(target, frame)

            rows_added += chunk_added
            if unparsed:
                append_unparsed(store_dir, channel, unparsed)
                all_unparsed.extend(unparsed)

            elapsed = time.monotonic() - t0
            log_row = {
                "channel": channel,
                "type": type_code,
                "start": win_start.strftime(FMT),
                "end": win_end.strftime(FMT),
                "rows": len(rows),
                "seconds": f"{elapsed:.3f}",
                "tries": stats.tries,
            }
            # An empty chunk, or one still filling up, must be asked for again later.
            if rows and win_end <= datetime.now():
                append_pull_log(store_dir, log_row)
            chunks_done += 1

    return {
        "chunks_done": chunks_done,
        "chunks_skipped": chunks_skipped,
        "rows_received": rows_received,
        "rows_added": rows_added,
        "unparsed": all_unparsed,
        "warnings": warnings,
    }

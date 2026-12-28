"""SCADA historical data connector package."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from connector.store import load_frames


def load(
    channel: str = "sv",
    device_ids: list[int] | None = None,
    start: str | datetime | None = None,
    end: str | datetime | None = None,
    store_dir: str | Path = "store",
) -> dict[int, pd.DataFrame]:
    """Load stored SCADA frames for the requested channel and window."""
    return load_frames(channel, device_ids, start, end, store_dir)


__all__ = ["load", "load_frames"]

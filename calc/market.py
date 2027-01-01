"""Saved stock prices as streams, shaped like WellData so every formula runs on them unchanged.

Bars sit in consecutive slots with closed hours removed. One 15-minute step of the calculation language is one bar, so
"7d" is 672 bars whatever the bar is. The times handed to the engine are only slot numbers. The real date and time of
each bar travels beside them in `bars`.
"""
from __future__ import annotations

import csv
import math
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

import numpy as np

from calc.values import STEP, CalcError, Val

FOLDER = Path(os.getenv("SANDBOX_MARKET") or Path(__file__).resolve().parents[1] / "market_data")
TICKERS = {"NVDA": "NVIDIA", "MSFT": "Microsoft", "AMZN": "Amazon", "TSLA": "Tesla", "XOM": "Exxon Mobil", "SPY": "S&P 500 fund"}
INTERVALS = ("hourly", "daily")
START = 946_684_800  # slot 0. Any multiple of a day works, because nothing shows it.
COMMANDS = [r".\.venv\Scripts\python.exe -m pip install yfinance==1.9.0", r".\.venv\Scripts\python.exe fetch_prices.py"]


def read(path: Path) -> dict[str, float]:
    """Close by bar. A row that cannot be read as a price above zero is left out, which shows as a gap."""
    out = {}
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            try:
                price = float(row["close"])
            except (KeyError, TypeError, ValueError):
                continue
            if row.get("bar") and math.isfinite(price) and price > 0:
                out[row["bar"]] = price
    return out


@lru_cache(maxsize=4)
def _load(files: tuple[tuple[str, str, int, int], ...]) -> tuple[tuple[str, ...], dict[str, np.ndarray]]:
    prices = {ticker: read(Path(path)) for ticker, path, _, _ in files}
    bars = tuple(sorted(set().union(*prices.values()))) if prices else ()
    out = {}
    for ticker, found in prices.items():
        values = np.array([found.get(b, math.nan) for b in bars], dtype=float)
        values.setflags(write=False)
        out[ticker] = values
    return bars, out


def load(interval: str) -> tuple[tuple[str, ...], dict[str, np.ndarray]]:
    """Every bar any ticker has, in order. A ticker without that bar is missing there. Read again when a file changes."""
    if interval not in INTERVALS:
        raise CalcError(f"{interval} is not hourly or daily", None, "", "Binding")
    files = []
    for ticker in TICKERS:
        path = FOLDER / f"{ticker}_{interval}.csv"
        if path.is_file():
            info = path.stat()
            files.append((ticker, str(path), info.st_mtime_ns, info.st_size))
    return _load(tuple(files))


class MarketField:
    """The parts of calc.data.Field that the engine asks for. There are no wells and no devices here."""
    names = {t: f"STK.{t}" for t in TICKERS}
    specs: dict[Any, Any] = {}
    devices: dict[int, Any] = {}

    def __init__(self, made: Callable[[], dict[str, Any]] = dict):
        self.made = made  # calculated streams saved on the Finance side

    def wells(self) -> list[int]:
        return []

    def device_for(self, type_code: str, well: Any) -> int:
        raise CalcError("Prices have no wells or equipment", None, "Use a ticker such as NVDA.", "Binding")


class MarketData:
    def __init__(self, interval: str, made: Callable[[], dict[str, Any]] = dict):
        self.bars, self.prices = load(interval)
        if not self.bars:
            raise CalcError(f"No {interval} prices are saved", None, "Run fetch_prices.py first.", "Data")
        self.field, self.well = MarketField(made), interval
        self.sources: dict[str, dict[str, Any]] = {}
        self.start, self.n = START, len(self.bars)
        self.times = self.start + STEP * np.arange(self.n)

    def stream(self, device: int, field_id: str, node: Any = None) -> Val:
        raise CalcError("Prices have no devices", node, "Use a ticker such as NVDA.", "Binding")

    def alias(self, name: str, node: Any = None) -> Val | None:
        if name not in TICKERS:
            return None
        self.sources[name] = {"device": "market", "field": name, "title": name, "unit": "USD"}
        values = self.prices.get(name)
        return Val(np.full(self.n, np.nan) if values is None else values, "num", "USD", name)


def bar_unit(unit: str) -> tuple[float, str | None]:
    """What to multiply by, and the new unit, for a result in hours or seconds."""
    return (4, "bars") if unit == "h" else (1 / STEP, "bars") if unit == "s" else (0.25, unit[:-2] + "/bar") if unit.endswith("/h") else (1, None)


def in_bars(result: dict[str, Any]) -> dict[str, Any]:
    """Hours and seconds mean nothing once closed hours are gone, so results in them are given in bars."""
    change = {}
    for o in result["outputs"]:
        factor, name = bar_unit(o["unit"] or "")
        if name and o["kind"] == "num":
            o["values"], o["unit"] = [None if v is None else v * factor for v in o["values"]], name
            change[o["name"]] = factor, name
    for overlay in result["overlays"]:
        for t in overlay["thresholds"]:
            if t["output"] in change:
                factor, t["unit"] = change[t["output"]]
                t["value"] *= factor
    return result


def describe(interval: str, made: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the page needs before it draws anything: the streams, and the real time of every bar."""
    from calc.streams import tags
    bars, prices = load(interval)
    return {"interval": interval, "saved": bool(bars), "commands": COMMANDS, "start": START * 1000, "step": STEP * 1000, "count": len(bars), "bars": list(bars),
            "tags": [{"names": [t], "type": "STK", "field": t, "title": t, "company": name, "unit": "USD", "kind": "num", "saved": t in prices} for t, name in TICKERS.items()]
                    + [t | {"unit": bar_unit(t["unit"])[1] or t["unit"], "saved": bool(bars)} for t in tags(made or {}, built_in=False)]}


def series(interval: str, names: list[str], made: Callable[[], dict[str, Any]] = dict) -> dict[str, Any]:
    from calc.engine import plain
    from calc.streams import resolve
    data, out = MarketData(interval, made), {}
    for name in names:
        val = resolve(data, name)
        if val is None:
            raise CalcError(f"No stock or calculated stream called {name}", None, "", "Binding")
        factor, unit = bar_unit(val.unit or "") if val.kind == "num" else (1, None)
        out[name] = {"kind": val.kind, "unit": unit or val.unit, "values": [None if v is None else v * factor for v in plain(val)] if unit else plain(val)}
    return {"start": START * 1000, "step": STEP * 1000, "count": data.n, "series": out}

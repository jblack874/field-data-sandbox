"""Shared pieces: errors, streams, durations and the 15-minute calculation grid."""
from __future__ import annotations

import math
import re
from typing import Any

import numpy as np

STEP = 900  # seconds between grid points


class CalcError(Exception):
    """A problem in the user's code. Always readable, and points at a line when it can."""

    def __init__(self, message: str, node: Any = None, hint: str = "", category: str = "Calculation"):
        super().__init__(message)
        self.message, self.hint, self.category = message, hint, category
        self.line = getattr(node, "lineno", None)
        self.column = getattr(node, "col_offset", -1) + 1 if node is not None else None

    def as_dict(self) -> dict[str, Any]:
        return {"category": self.category, "message": self.message, "hint": self.hint,
                "line": self.line, "column": self.column}


class Val:
    """A stream on the grid, or a single value.

    kind is num, bool, cat, state, text or group. num and bool streams are float arrays where nan means
    unknown; bool uses 1 and 0. cat and state streams are object arrays where None means unknown.
    """

    __slots__ = ("data", "kind", "unit", "name", "lookback", "trace", "extra")

    def __init__(self, data: Any, kind: str = "num", unit: str | None = None, name: str | None = None,
                 lookback: int = 0, trace: dict | None = None, extra: dict | None = None):
        self.data, self.kind, self.unit, self.name = data, kind, unit, name
        self.lookback, self.trace, self.extra = lookback, trace, extra

    @property
    def scalar(self) -> bool:
        return not isinstance(self.data, np.ndarray)

    def at(self, i: int) -> Any:
        """The value at one grid point, with None for unknown."""
        v = self.data if self.scalar else self.data[i]
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return None
        if self.kind == "bool":
            return bool(v)
        return float(v) if self.kind == "num" else v

    def full(self, n: int) -> np.ndarray:
        if not self.scalar:
            return self.data
        if self.kind in ("num", "bool"):
            return np.full(n, float(self.data))
        out = np.empty(n, dtype=object)
        out[:] = self.data
        return out


class Span:
    """A length of time, written "6h", or a number of readings, written "4obs"."""

    PATTERN = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(m|h|d|obs)\s*$")

    def __init__(self, text: Any, node: Any = None):
        found = self.PATTERN.match(text) if isinstance(text, str) else None
        if not found:
            raise CalcError(f"{text!r} is not a length of time", node, 'Write it like "30m", "6h", "7d" or "4obs".', "Syntax")
        size, unit = float(found[1]), found[2]
        self.text, self.counted = text.strip(), unit == "obs"
        self.seconds = size * {"m": 60, "h": 3600, "d": 86400, "obs": STEP}[unit]
        if self.seconds % STEP or self.seconds <= 0:
            raise CalcError(f'"{self.text}" does not fit the 15-minute data', node, "Use a multiple of 15 minutes.", "Limit")
        self.steps = int(self.seconds // STEP)
        if self.seconds > 120 * 86400:
            raise CalcError(f'"{self.text}" is longer than the 120-day limit', node, "", "Limit")

    def needed(self) -> int:
        """Readings in a row for a condition to have lasted this long. 30m needs three: 0, 15 and 30 minutes."""
        return self.steps if self.counted else self.steps + 1


def show(value: Any, unit: str | None = None) -> str:
    """Short text for a value in an explanation."""
    if value is None:
        return "missing"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        text = f"{value:.4g}" if abs(value) < 1 else f"{value:,.2f}".rstrip("0").rstrip(".")
        return f"{text} {unit}" if unit else text
    return str(value)

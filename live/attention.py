"""Incremental B33 on closed 15-minute bars. No look-ahead or history scans."""
from __future__ import annotations

from bisect import bisect_left, insort
from collections import deque
from dataclasses import dataclass
from math import fsum

from calc.beta_attention import LIMIT


WEEK = 7 * 96
MONTH = 30 * 96
HISTORY_BARS = WEEK + MONTH


def wilder(gain, loss, change, seen, period):
    k = 1 / min(seen, period)
    return (gain + k * (max(change, 0.) - gain), loss + k * (max(-change, 0.) - loss))


@dataclass
class Momentum:
    """B33's own RSI and frozen check can see more history than the original live outputs."""
    last: float | None = None
    seen: int = 0
    gain: float = 0.
    loss: float = 0.
    gap: int = 0
    valid: int = 0
    identical: int = 0

    def step(self, close):
        if close is None:
            self.gap += 1
            self.valid = self.identical = 0
            return None, None
        if self.gap > 16:
            self.last = None
            self.gain = self.loss = 0.
            self.seen = 0
        self.gap = 0
        self.valid += 1
        self.identical = self.identical + 1 if self.last == close else 1
        frozen = self.identical >= 13 if self.valid >= 13 else None
        slow = None
        if self.last is not None:
            self.seen += 1
            self.gain, self.loss = wilder(self.gain, self.loss, close - self.last, self.seen, 21)
            if self.seen >= 21 and self.gain + self.loss > 1e-12:
                slow = 100 * self.gain / (self.gain + self.loss)
        self.last = close
        return slow, frozen


class Window:
    """Keep nulls on the clock, but exclude them from linear quantiles."""
    def __init__(self, size, values=()):
        self.slots = deque(values, maxlen=size)
        self.ordered = sorted(x for x in self.slots if x is not None)

    def append(self, value):
        if len(self.slots) == self.slots.maxlen:
            old = self.slots[0]
            if old is not None:
                self.ordered.pop(bisect_left(self.ordered, old))
        self.slots.append(value)
        if value is not None:
            insort(self.ordered, value)

    def quantile(self, p):
        position = (len(self.ordered) - 1) * p
        i = int(position)
        lo = self.ordered[i]
        if position == i:
            return lo
        return lo + (self.ordered[i + 1] - lo) * (position - i)


def _distance(history, value):
    if value is None or len(history.ordered) < 336:
        return None
    recent = [history.slots[i] for i in (-3, -2, -1) if history.slots[i] is not None]
    spread = (history.quantile(.84) - history.quantile(.16)) / 2
    if len(recent) < 2 or spread <= 1e-12:
        return None
    recent.append(value)
    return (fsum(recent) / len(recent) - history.quantile(.5)) / spread


def _outside(history, value):
    if value is None or len(history.ordered) < 720:
        return None
    mid = history.quantile(.5)
    width = history.quantile(.95) - mid if value >= mid else mid - history.quantile(.05)
    return abs((value - mid) / width) >= LIMIT if width > 1e-12 else None


class Attention:
    """Seven days of closes and thirty days of Distance and RSI(21), per stream."""
    def __init__(self, saved=None):
        saved = saved or {}
        self.closes = Window(WEEK, saved.get("closes", ()))
        self.distances = Window(MONTH, saved.get("distances", ()))
        self.slow = Window(MONTH, saved.get("slow", ()))
        self.pending = saved.get("pending", False)
        self.momentum = Momentum(**saved.get("momentum", {}))

    def save(self):
        return dict(closes=list(self.closes.slots), distances=list(self.distances.slots),
                    slow=list(self.slow.slots), pending=self.pending, momentum=vars(self.momentum).copy())

    def step(self, close):
        slow, frozen = self.momentum.step(close)
        distance = _distance(self.closes, close)
        away = _outside(self.distances, distance)
        momentum = _outside(self.slow, slow)
        # Current inputs are eligible for the next bar's thresholds only.
        self.closes.append(close)
        self.distances.append(distance)
        self.slow.append(slow)

        # Workbench's three-valued OR, frozen veto, and hold_for(..., "15m").
        # A false condition clears immediately. Unknown pauses the two-point hold.
        if frozen is True or (away is False and momentum is False):
            self.pending = False
            return False
        if frozen is None or not (away or momentum):
            return None
        qualified = self.pending
        self.pending = True
        return qualified

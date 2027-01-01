"""Calendar and measured-quantity clocks. Empty observations are counted, never interpolated."""
from __future__ import annotations

from dataclasses import dataclass

FIFTEEN = 900_000
MINUTE = 60_000


@dataclass(frozen=True)
class Bar:
    stream: str
    bar_type: str
    open_ts: int
    close_ts: int
    sequence: int
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    mean: float | None
    reading_count: int
    missing_count: int
    quantity: float | None

    @property
    def bar_id(self):
        return f"{self.stream}/{self.bar_type}/{self.open_ts}/{self.close_ts}/{self.sequence}"


@dataclass
class Bucket:
    begin: int
    first: float | None = None
    high: float | None = None
    low: float | None = None
    last: float | None = None
    total: float = 0.
    count: int = 0
    missing: int = 0

    def add(self, value):
        if value is None:
            self.missing += 1
            return
        if not self.count:
            self.first = self.high = self.low = value
        self.high = max(self.high, value)
        self.low = min(self.low, value)
        self.last = value
        self.total += value
        self.count += 1

    def bar(self, stream, kind, end, sequence=0, quantity=None):
        return Bar(stream, kind, self.begin, end, sequence, self.first, self.high, self.low,
                   self.last, self.total / self.count if self.count else None, self.count, self.missing, quantity)


class TimeBars:
    """One bucket per numeric stream. Supply an explicit null for each missing sample."""
    def __init__(self, start, width=FIFTEEN):
        self.width = width
        self.kind = "TIME_15M" if width == FIFTEEN else "TIME_1M"
        self.begin = start - start % width
        self.partial = {}

    def add(self, r):
        if r.stream not in self.partial:
            self.partial[r.stream] = Bucket(self.begin)
        self.partial[r.stream].add(r.value)

    def advance(self, until):
        if until < self.begin + self.width:
            return []
        end = self.begin + self.width
        finished = [bucket.bar(k, self.kind, end) for k, bucket in self.partial.items()]
        self.partial.clear()
        self.begin = until - until % self.width
        return finished


class VolumeBars:
    """Each rate sample represents one metered interval. Split a crossing sample, retaining its remainder."""
    def __init__(self, threshold=10., interval_s=5):
        if threshold <= 0 or interval_s <= 0:
            raise ValueError("Choose a positive gas quantity and sampling interval.")
        self.threshold, self.interval_s = threshold, interval_s
        self.partial = None
        self.quantity = 0.
        self.sequence = 0

    def step(self, reading):
        if self.partial is None:
            self.partial = Bucket(reading.ts - self.interval_s * 1000)
        if reading.value is None or reading.value < 0:
            self.partial.add(None)
            return []
        amount = reading.value * self.interval_s / 86400
        out = []
        while self.quantity + amount >= self.threshold:
            self.partial.add(reading.value)
            amount -= self.threshold - self.quantity
            self.sequence += 1
            out.append(self.partial.bar(reading.stream, f"VOLUME_{self.threshold:g}MCF", reading.ts,
                                        self.sequence, self.threshold))
            self.quantity = 0.
            self.partial = Bucket(reading.ts)
        if amount > 0 or reading.value == 0:
            self.partial.add(reading.value)
            self.quantity += amount
        return out

    def save(self):
        return {"quantity": self.quantity, "sequence": self.sequence,
                "partial": vars(self.partial).copy() if self.partial is not None else None}

    def load(self, saved):
        self.quantity, self.sequence = saved["quantity"], saved["sequence"]
        self.partial = Bucket(**saved["partial"]) if saved["partial"] else None
        return self

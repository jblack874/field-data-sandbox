"""Only match a value already received, within its own age limit."""
from __future__ import annotations

from live.contract import Reading


def asof(rows: list[tuple[Reading, int]], now: int, max_age_ms: int) -> Reading | None:
    """Rows pair readings with their arrival times. A newer null masks an older value."""
    eligible = (r for r, arrived in rows if now - max_age_ms <= r.ts <= now and arrived <= now)
    return max(eligible, key=lambda r: r.ts, default=None)


class Aligner:
    """For feeds already in event order. Late arrivals are replayed in order by the worker."""
    def __init__(self, intervals_s: dict[str, int], age: int = 3):
        self.limits = {k: v * age * 1000 for k, v in intervals_s.items()}
        self.last = {}

    def put(self, reading: Reading):
        old = self.last.get(reading.stream)
        if old is None or old[0] <= reading.ts:
            self.last[reading.stream] = [reading.ts, reading.value]

    def value(self, stream: str, at: int):
        pair = self.last.get(stream)
        if pair is not None and 0 <= at - pair[0] <= self.limits[stream]:
            return pair[1]
        return None

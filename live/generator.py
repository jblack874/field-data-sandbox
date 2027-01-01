"""Synthetic source. The value depends on the stream, timestamp, seed and scheduled events."""
from __future__ import annotations

import json
import math
from pathlib import Path
from collections import defaultdict
from live.bars import FIFTEEN
from live.contract import Reading, Stream


def _catalog():
    data = json.loads(Path(__file__).with_name("streams.json").read_text(encoding="utf8"))
    return {entry["stream"]: Stream(**entry) for entry in data}


STREAMS = _catalog()
FIELD_STREAMS = frozenset(name for name, s in STREAMS.items() if s.kind == "num" and s.device != "90001")
EVENT_TAGS = {
    "hard_drop": "BT_HARD_DROP", "v_snap": "BT_V_SNAP", "frozen": "BT_FROZEN",
    "lost": "BT_LOST", "shut_in": "BT_SHUT_IN",
}


def _test(tag, ts, slot, noise, events):
    """Time in the shape is counted in native readings, not 15-minute bars."""
    status = tag == "BT_STATUS"
    active = events.get("BT_SHUT_IN" if status else tag, ())
    for start, end in reversed(active):
        if start <= ts < end:
            i = (ts - start) // 5000
            if status:
                return "SHUT IN"
            if tag == "BT_LOST":
                return None
            if tag == "BT_FROZEN":
                return 200.0
            if tag == "BT_SHUT_IN":
                return 200.0 + min(30, i * .5) + noise
            drop = min(i + 1, 12)
            if tag == "BT_V_SNAP":
                drop = max(0, min(drop, 23 - i))
            return 200.0 - 2 * drop + noise
    if status:
        return "RUNNING"
    t = slot % 576
    if tag == "BT_GAPS" and (noise < -.94 or t in (120, 121)):
        return None
    if tag == "BT_SLOW_SLIDE":
        return 200.0 - .15 * min(t, 288) + noise
    if tag == "BT_DOUBLE_DOWN":
        return 200.0 - 2 * (min(t, 12) + max(0, min(t - 18, 12))) + noise
    if tag == "BT_STAIRS":
        return 200.0 - 3 * min(t // 20, 5) + noise
    if tag == "BT_SPIKE" and t == 80:
        return 208.0
    if tag == "BT_BURSTS":
        return 200.0 + (4 if (slot // 96) % 2 else .5) * noise
    if tag == "BT_SNAP_FASTER":
        j = slot % 48
        return 200.0 - 24 * max(0, min(j / 12, 1 - (j - 12) / (20 if t < 288 else 6))) + noise
    return 200.0 + noise


class Generator:
    def __init__(self, seed: int = 41):
        self.events = defaultdict(list)
        self.by_step = defaultdict(list)
        for index, spec in enumerate(STREAMS.values()):
            salt = (index + 1) * 97531 + seed
            self.by_step[spec.interval_s * 1000].append((spec, salt))

    def trigger(self, event: str, at_ms: int, duration_ms: int):
        if event not in EVENT_TAGS or not isinstance(duration_ms, int) or duration_ms <= 0:
            raise ValueError("Choose hard_drop, v_snap, frozen, lost or shut_in and a positive duration in ms.")
        active = self.events[EVENT_TAGS[event]]
        item = (at_ms, at_ms + duration_ms)
        if item not in active:
            active.append(item)
            active.sort()

    def _sample(self, spec, salt, ts, slot, wave):
        value = spec.sample
        if spec.kind == "num" or spec.tag == "BT_STATUS":
            # A bounded, repeatable perturbation for this sample, without a shared RNG.
            n = (slot * 2654435761 + salt) & 0xffffffff
            n = ((n ^ (n >> 16)) * 2246822519) & 0xffffffff
            noise = n / 2147483648 - 1
            if spec.device == "90001":
                value = _test(spec.tag, ts, slot, noise, self.events)
            else:
                value = value * (1 + .012 * wave + .009 * noise)
            if isinstance(value, float):
                value = round(value, 5)
        return value

    def prior_closes(self, end, count):
        """Last scheduled sample before each UTC close, on the same clock as readings().

        Field inputs have no injected gaps. Test shapes may have gaps and require
        the full native samples, so this shortcut never applies to the bench.
        """
        for step, specs in self.by_step.items():
            for spec, salt in specs:
                if spec.stream not in FIELD_STREAMS:
                    continue
                closes = []
                for boundary in range(end - (count - 1) * FIFTEEN, end + 1, FIFTEEN):
                    slot = (boundary - 1) // step
                    closes.append(self._sample(spec, salt, slot * step, slot, math.sin(slot / 160)))
                yield spec.stream, closes

    def readings(self, start: int, end: int, *, streams=None) -> list[Reading]:
        rows = []
        for step, specs in self.by_step.items():
            if streams is not None:
                specs = [(s, salt) for s, salt in specs if s.stream in streams]
            if not specs:
                continue
            for ts in range(start + (-start % step), end, step):
                slot = ts // step
                wave = math.sin(slot / 160)
                for spec, salt in specs:
                    value = self._sample(spec, salt, ts, slot, wave)
                    rows.append(Reading(spec.stream, ts, value))
        rows.sort(key=lambda r: (r.ts, r.stream))
        return rows

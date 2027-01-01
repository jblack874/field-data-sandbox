"""Rolling five-minute tubing minus casing pressure. Pure, checkpointable and time based."""
from __future__ import annotations

from collections import deque
from live.align import Aligner
from live.contract import Reading, Stream
from live.generator import STREAMS

INPUTS = {s.stream: s.interval_s for s in STREAMS.values() if s.tag in ("TP", "CP")}
CALCULATED = {
    s.device + ".DP_AVG": Stream(s.device + ".DP_AVG", "DP_AVG", s.device, s.interval_s, "psi", "num", None, True)
    for s in STREAMS.values() if s.tag == "TP"
}


class Calculated:
    def __init__(self):
        self.aligned = Aligner(INPUTS)
        self.windows = {k: deque() for k in CALCULATED}

    def step(self, now, new):
        due = set()
        for reading in new:
            if reading.stream in INPUTS:
                self.aligned.put(reading)
                due.add(reading.stream.split(".")[0])
        out = []
        for device in sorted(due):
            name = device + ".DP_AVG"
            window = self.windows[name]
            tp, cp = (self.aligned.value(device + "." + f, now) for f in ("F7", "F8"))
            while window and window[0][0] <= now - 300000:
                window.popleft()
            avg = None
            if tp is not None and cp is not None:
                window.append([now, tp - cp])
                if now - window[0][0] >= 300000 - CALCULATED[name].interval_s * 1000:
                    avg = sum(v for _, v in window) / len(window)
            out.append(Reading(name, now, avg))
        return out

    def save(self):
        return {"last": self.aligned.last.copy(), "windows": {k: list(q) for k, q in self.windows.items()}}

    def load(self, saved):
        self.aligned.last = saved["last"].copy()
        self.windows = {k: deque(q) for k, q in saved["windows"].items()}

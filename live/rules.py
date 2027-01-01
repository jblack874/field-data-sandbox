"""Local information only. No network, equipment commands or wall clock."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path

from live.calculated import CALCULATED, Calculated
from live.contract import Reading, StateEvent
from live.generator import STREAMS

CONFIG = json.loads(Path(__file__).with_name("rules.json").read_text(encoding="utf8"))


def duration(text):
    return int(text[:-1]) * {"s": 1000, "m": 60000, "h": 3600000}[text[-1]]


@dataclass
class Timer:
    active: bool = False
    entered: int | None = None
    up: int = 0
    down: int = 0
    notified: bool = False


class Rule:
    """Qualification counts good samples. Notification measures elapsed time in the active state."""
    def __init__(self, spec: dict, device: str, interval_ms: int):
        self.spec, self.device, self.period = spec, device, interval_ms
        self.timer = Timer()
        self.enter_ms = duration(spec["enter_for"])
        self.clear_ms = duration(spec["clear_for"])
        self.notify_ms = duration(spec["notify_after"])

    @property
    def state(self):
        return self.spec["state"] if self.timer.active else "NORMAL"

    def step(self, ts, value, status="LIVE"):
        previous = self.state
        t, s = self.timer, self.spec

        def event(kind, why):
            return StateEvent(s["name"], self.device, ts, kind, self.state, previous, value, why)

        if status in ("EXPECTED_DOWN", "NO_SIGNAL", "FROZEN") or (
            value is None and s.get("on_missing") == "exit"
        ):
            self.timer = Timer()
            return [event("exit", f"Closed quietly because the input is {status}.")] if t.active else []
        if value is None or status == "BRIEF_GAP":
            return []
        above = s["direction"] == "high"
        entering = value >= s["enter"] if above else value <= s["enter"]
        clearing = value <= s["clear"] if above else value >= s["clear"]
        t.up = t.up + 1 if entering else 0
        t.down = t.down + 1 if clearing and not entering else 0
        events = []
        if not t.active and (t.up - 1) * self.period >= self.enter_ms:
            t.active, t.entered, t.notified = True, ts, False
            events.append(event("enter", f"{value:.2f} met the {s['enter']} limit for {s['enter_for']}."))
        elif t.active and (t.down - 1) * self.period >= self.clear_ms:
            self.timer = Timer()
            return [event("exit", f"{value:.2f} met the {s['clear']} clear limit for {s['clear_for']}.")]
        if t.active and not t.notified and ts - t.entered >= self.notify_ms:
            t.notified = True
            events.append(event("notify", f"{self.state} for {s['notify_after']}. Recorded locally."))
        return events


@dataclass
class Signal:
    last: float | None = None
    unchanged: int | None = None
    missed_ms: int = 0
    status: str = "LIVE"

    def step(self, r, expected, brief_ms, frozen_ms, interval_ms):
        if expected:
            self.last = self.unchanged = None
            self.missed_ms, self.status = 0, "EXPECTED_DOWN"
        elif r.value is None:
            self.missed_ms += interval_ms
            self.status = "BRIEF_GAP" if self.missed_ms < brief_ms else "NO_SIGNAL"
            self.last = self.unchanged = None
        else:
            if r.value != self.last:
                self.unchanged = r.ts
            self.last, self.missed_ms = r.value, 0
            self.status = "FROZEN" if r.ts - self.unchanged >= frozen_ms else "LIVE"
        return self.status


class Rules:
    def __init__(self, quick=False):
        timing = CONFIG["quick"] if quick else CONFIG
        self.brief_ms, self.frozen_ms = timing["brief_ms"], timing["frozen_ms"]
        self.signals = {k: Signal() for k, s in STREAMS.items() if s.kind == "num"}
        self.calculated = Calculated()
        self.rules = {}
        for spec in CONFIG["rules"]:
            for name, stream in (STREAMS | CALCULATED).items():
                if stream.tag in spec["tags"]:
                    self.rules[name] = Rule(dict(spec, name=spec["name"] + "/" + name),
                                            stream.device, stream.interval_s * 1000)
        self.lost = {}
        self.expected = False
        self.attention = set()

    def step(self, now: int, new: list[Reading]) -> tuple[list[Reading], list[StateEvent]]:
        """Apply one timestamp as a group, so status and value arrival order cannot change the result."""
        for r in new:
            if r.stream == "90001.BT_STATUS":
                self.expected = r.value == "SHUT IN"
        derived = self.calculated.step(now, new)
        events = []
        for r in new:
            if r.stream not in self.signals:
                continue
            spec = STREAMS[r.stream]
            device = spec.device
            sig = self.signals[r.stream]
            old = sig.status
            word = sig.step(r, self.expected and spec.tag == "BT_SHUT_IN",
                            self.brief_ms, self.frozen_ms, spec.interval_s * 1000)
            if old != word:
                rule = "signal/" + r.stream
                if old in ("FROZEN", "EXPECTED_DOWN"):
                    events.append(StateEvent(rule, device, now, "exit", word, old, r.value,
                                             f"{spec.tag} left {old}."))
                if word in ("FROZEN", "EXPECTED_DOWN"):
                    events.append(StateEvent(rule, device, now, "enter", word, old, r.value,
                                             f"{spec.tag} is {word}. Ignore its alarms."))
            if r.stream in self.rules:
                events.extend(self.rules[r.stream].step(now, r.value, word))
        # Group after all updates. Several silent inputs on one device produce only one alert.
        silent = {}
        for name, sig in self.signals.items():
            if sig.status == "NO_SIGNAL":
                silent.setdefault(STREAMS[name].device, name)
        for device in sorted(set(silent) ^ set(self.lost)):
            if device in silent:
                events.append(StateEvent("signal/" + silent[device], device, now, "signal_lost", "NO_SIGNAL",
                                         "BRIEF_GAP", None, "One or more inputs stopped reporting."))
            else:
                events.append(StateEvent("signal/" + self.lost[device], device, now, "exit", "LIVE",
                                         "NO_SIGNAL", None, "The device is no longer missing readings."))
        self.lost = {d: self.lost.get(d, name) for d, name in silent.items()}
        for r in derived:
            base = r.stream.split(".")[0]
            pair = [self.signals[base + "." + k].status for k in ("F7", "F8")]
            status = next((w for w in ("NO_SIGNAL", "FROZEN", "BRIEF_GAP") if w in pair), "LIVE")
            events.extend(self.rules[r.stream].step(now, r.value, status))
        return derived, events

    def close_attention(self, bar, alarm):
        """Log B33 edges on the closed time bar, with the signal quality at that boundary."""
        name = bar.stream
        status = self.signals[name].status
        active = name in self.attention
        if status in ("EXPECTED_DOWN", "NO_SIGNAL", "FROZEN"):
            alarm = False
            why = f"Closed quietly because the input is {status}."
        elif status == "BRIEF_GAP" or alarm is None:
            return []
        elif alarm:
            why = "B33 held for two qualifying closes. Distance or RSI(21) exceeded its usual range."
        else:
            why = "B33 cleared on the completed 15-minute bar."
        if active == alarm:
            return []
        if alarm:
            self.attention.add(name)
        else:
            self.attention.remove(name)
        return [StateEvent("B33/" + name, STREAMS[name].device, bar.close_ts,
                           "enter" if alarm else "exit", "ATTENTION" if alarm else "NORMAL",
                           "ATTENTION" if active else "NORMAL", bar.close, why)]

    def save(self):
        return {"attention": sorted(self.attention), "calculated": self.calculated.save(), "expected": self.expected, "lost": self.lost.copy(),
                "signals": {k: vars(s).copy() for k, s in self.signals.items()},
                "timers": {k: asdict(rule.timer) for k, rule in self.rules.items()}}

    def load(self, saved):
        self.attention = set(saved.get("attention", ()))
        self.calculated.load(saved["calculated"])
        self.expected, self.lost = saved["expected"], saved["lost"].copy()
        self.signals = {k: Signal(**v) for k, v in saved["signals"].items()}
        for k, state in saved["timers"].items():
            self.rules[k].timer = Timer(**state)

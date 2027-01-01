"""One update per closed bar. Hold only the current estimates and bounded windows."""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right, insort
from collections import deque
from copy import deepcopy

import numpy as np

from live.attention import Attention

TRANSITION = np.array([[1, 1, .5], [0, .94, 1], [0, 0, .85]])
NOISE = np.diag([1, 1.5, .5]) * .05
BASE_OUTPUTS = ("rsi", "rsi_fast", "rsi_slow", "rolling_delta", "resistance_band", "move_size",
                "kalman_speed", "rarity", "band_rarity", "is_frozen")
OUTPUTS = BASE_OUTPUTS + ("B33",)


class Rarity:
    """Keep missing slots in the time window. Count ties on both tails."""
    def __init__(self, window=2880, side="both", min_coverage=.5):
        if window < 20 or not 0 <= min_coverage <= 1 or side not in ("both", "low", "high"):
            raise ValueError("Check the rarity window, side and coverage.")
        self.window, self.side = window, side
        self.minimum = max(20, math.ceil(window * min_coverage))
        self.queue, self.sorted = deque(), []

    def step(self, value):
        q, ordered = self.queue, self.sorted
        if len(q) == self.window:
            old = q.popleft()
            if old is not None:
                ordered.pop(bisect_left(ordered, old))
        q.append(value)
        if value is None:
            return None
        insort(ordered, value)
        n = len(ordered)
        if n < self.minimum:
            return None
        low = bisect_right(ordered, value)
        high = n - bisect_left(ordered, value)
        hits = {"low": low, "high": high, "both": 2 * min(low, high)}[self.side]
        return max(1., n / hits)


class Mean:
    """Compensated addition and removal keep repeated band values tied when ranked."""
    def __init__(self):
        self.values = []
        self.total = self.add_error = self.remove_error = 0.

    def step(self, value):
        if len(self.values) == 4:
            remove = -self.values.pop(0) - self.remove_error
            diff = self.total + remove
            self.remove_error = diff - self.total - remove
            self.total = diff
        self.values.append(value)
        add = value - self.add_error
        total = self.total + add
        self.add_error = total - self.total - add
        self.total = total
        if len(self.values) == 4:
            if min(self.values) == max(self.values):
                return value
            if min(self.values) >= 0 and total < 0 or max(self.values) < 0 and total > 0:
                return 0.
            return total / 4
        return None


class BetaState:
    """Default Beta settings. Time bars use 15-minute slots. Volume bars use their own bar clock."""
    def __init__(self, *, time_bars=True):
        self.attention = Attention() if time_bars else None
        self.last_close_ts = None
        self.raw_rank, self.band_rank = Rarity(), Rarity()
        self._reset()

    def _reset(self):
        self.gap = self.seen = self.valid = self.identical = 0
        self.last = None
        self.averages = [[0., 0.] for _ in range(3)]
        self.delta, self.band = Mean(), Mean()
        self.squared = self.weight = 0.
        self.estimate = np.zeros(3)
        self.covariance = np.eye(3) * 2.5

    def _wilder(self, change, result):
        pulls = []
        for (period, name), pair in zip(((14, "rsi"), (6, "rsi_fast"), (21, "rsi_slow")), self.averages):
            k = 1 / min(self.seen, period)
            pair[0] += k * (max(change, 0.) - pair[0])
            pair[1] += k * (max(-change, 0.) - pair[1])
            gain, loss = pair
            if self.seen < period or gain + loss <= 1e-12:
                continue
            result[name] = 100 * gain / (gain + loss)
            if period != 14:
                floor = max(1e-12, .001 * (gain + loss))
                pulls.append(float(.5 * np.log(max(gain, floor) / max(loss, floor))))
        if len(pulls) == 2:
            result["rolling_delta"] = self.delta.step(result["rsi_fast"] - result["rsi_slow"])
            result["resistance_band"] = self.band.step(pulls[0] - pulls[1])

    def _speed(self, value, change, result):
        # Use yesterday's estimate of a normal step, then update it with this reading.
        unit = math.sqrt(self.squared) if self.seen > 40 else 0.
        if unit > 1e-12:
            predicted = TRANSITION @ self.estimate
            cov = TRANSITION @ self.covariance @ TRANSITION.T + NOISE
            gain = cov[:, 0] / (cov[0, 0] + 1)
            self.estimate = predicted + gain * (value - predicted[0])
            self.covariance = cov - np.outer(gain, cov[0])
            result["kalman_speed"] = float(self.estimate[1] / unit)
            result["move_size"] = change / unit
        else:
            self.estimate = np.array([value, 0., 0.])
        self.weight *= 1 - 2 / 41
        square = change * change
        if self.squared != square:
            self.squared = (self.squared * self.weight + square) / (self.weight + 1)
        self.weight += 1

    def step(self, close_ts: int, value: float | None):
        """Use one call per bar, including empty bars. Ignore bars already applied."""
        if self.last_close_ts is not None and close_ts <= self.last_close_ts:
            return None
        self.last_close_ts = close_ts
        result = dict.fromkeys(BASE_OUTPUTS)
        if value is None or not math.isfinite(value):
            value = None
            self.gap += 1
            self.valid = self.identical = 0
        else:
            value = float(value)
            if self.gap > 16:
                self._reset()
            self.gap = 0
            self.valid += 1
            self.identical = self.identical + 1 if value == self.last else 1
            if self.valid >= 13:
                result["is_frozen"] = self.identical >= 13
            if self.last is not None:
                self.seen += 1
                change = value - self.last
                self._wilder(change, result)
                self._speed(value, change, result)
            self.last = value
        result["rarity"] = self.raw_rank.step(value)
        result["band_rarity"] = self.band_rank.step(result["resistance_band"])
        if self.attention is not None:
            result["B33"] = self.attention.step(value, result["rsi_slow"], result["is_frozen"])
        return result

    def save(self):
        saved = {name: deepcopy(getattr(self, name)) for name in
                 ("last_close_ts", "gap", "seen", "valid", "identical", "last", "averages", "squared", "weight")}
        for name in ("delta", "band"):
            saved[name] = deepcopy(vars(getattr(self, name)))
        for name in ("estimate", "covariance"):
            saved[name] = getattr(self, name).tolist()
        for name in ("raw_rank", "band_rank"):
            saved[name] = list(getattr(self, name).queue)
        if self.attention is not None:
            saved["attention"] = self.attention.save()
        return saved

    def load(self, saved):
        for k, value in saved.items():
            if k == "attention":
                self.attention = Attention(value)
            elif k in ("raw_rank", "band_rank"):
                rank = Rarity()
                rank.queue = deque(value)
                rank.sorted = sorted(v for v in value if v is not None)
                setattr(self, k, rank)
            elif k in ("delta", "band"):
                vars(getattr(self, k)).update(deepcopy(value))
            elif k in ("estimate", "covariance"):
                setattr(self, k, np.array(value))
            else:
                setattr(self, k, deepcopy(value))
        return self


def batch_results(values, *, time_bars=True):
    """Independent audit. Call the Workbench library once per output and history."""
    from types import SimpleNamespace
    from calc.functions import REGISTRY
    from calc.values import Val
    import calc.beta  # register the Workbench functions

    ctx = SimpleNamespace(n=len(values))
    x = np.asarray(values, dtype=float)

    def evaluate(name, source=x, **updates):
        entry = REGISTRY[name]
        args = {k: default for k, _, default in entry.params if k != "x"}
        return entry.impl(ctx, Val(source), **(args | updates)).data

    out = {name: evaluate(name) for name in ("rsi", "rolling_delta", "resistance_band", "move_size",
                                             "kalman_speed", "rarity", "is_frozen")}
    out["rsi_fast"], out["rsi_slow"] = evaluate("rsi", bars=6), evaluate("rsi", bars=21)
    out["band_rarity"] = evaluate("rarity", out["resistance_band"])
    if time_bars:
        from calc.beta_attention import compute_attention
        out["B33"] = compute_attention(x, out["rsi_slow"], out["is_frozen"])["B33"]
    return out

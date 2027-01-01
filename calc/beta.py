"""Beta momentum functions: how hard a signal is moving, and how unusual that is for this one asset.

Same null rules throughout. A missing reading gives a missing result, the memory holds still, and it does not
count as a bar. A gap longer than `restart` empties the memory, so the result stays missing until warm again.
Nothing here looks ahead.
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

from calc.functions import finite, flags, fn
from calc.values import CalcError, Span, Val

GAP_NOTE = "A missing reading pauses it. A gap longer than restart starts the warm-up again. Missing while the signal has not moved at all."
OWN = "Compares the asset only with its own past readings, never with the future or with other assets."


def whole(value: float, name: str, low: int = 1, high: int = 500) -> int:
    if value != int(value) or not low <= value <= high:
        raise CalcError(f"{name} must be a whole number from {low} to {high}")
    return int(value)


def span(value: Any) -> Span:
    """The language hands over a default as plain text, and a typed value as a Span."""
    return value if isinstance(value, Span) else Span(value)


def averages(x: np.ndarray, bars: int, restart: int) -> tuple[np.ndarray, np.ndarray]:
    """Wilder's average gain and average loss. Seeded with the plain mean of the first `bars` changes."""
    up, down = np.full(len(x), math.nan), np.full(len(x), math.nan)
    last, gap, seen, g, l = math.nan, 0, 0, 0.0, 0.0
    for i, v in enumerate(x.tolist()):
        if v != v:
            gap += 1
            continue
        if gap > restart:
            last, seen, g, l = math.nan, 0, 0.0, 0.0
        gap = 0
        if last == last:
            change, seen = v - last, seen + 1
            k = 1 / min(seen, bars)
            g, l = g + k * (max(change, 0.0) - g), l + k * (max(-change, 0.0) - l)
            if seen >= bars and g + l > 1e-12:
                up[i], down[i] = g, l
        last = v
    return up, down


def steady(x: np.ndarray, source: np.ndarray, bars: int, restart: int) -> np.ndarray:
    """Plain average of the last `bars` valid results. A short gap pauses it; a long one starts it again."""
    at = pd.Series(np.flatnonzero(~np.isnan(source)))
    run = pd.Series((at.diff() > restart + 1).cumsum().to_numpy(), index=at.to_numpy())
    s = pd.Series(x).dropna()
    out = s.groupby(run.reindex(s.index)).rolling(bars, min_periods=bars).mean().droplevel(0)
    return out.reindex(range(len(x))).to_numpy(dtype=float)


def pair(x: Val, n: int, fast: float, slow: float, restart: Span) -> tuple[Any, Any]:
    f, s = whole(fast, "fast"), whole(slow, "slow")
    if f >= s:
        raise CalcError("fast must be smaller than slow")
    data = finite(x.full(n))
    return averages(data, f, span(restart).steps), averages(data, s, span(restart).steps)


@fn("rsi", 'x:num bars:number=14 restart:span=4h', "stateful", "Share of recent movement that was upward, 0 to 100. 50 is balanced.",
    "rsi(TP, 6)", GAP_NOTE, "0 to 100")
def _rsi(ctx: Any, x: Val, bars: float, restart: Span) -> Val:
    b = whole(bars, "bars")
    up, down = averages(finite(x.full(ctx.n)), b, span(restart).steps)
    return Val(100 * up / (up + down), "num", None, None, x.lookback + b * 10 * 900)


@fn("rolling_delta", 'x:num fast:number=6 slow:number=21 smooth:number=4 restart:span=4h', "stateful",
    "Fast RSI minus slow RSI, averaged. Negative means recent movement is turning down against the longer run.",
    "rolling_delta(TP)", GAP_NOTE + " Shrinks back toward zero when both RSIs are pinned.", "RSI points")
def _delta(ctx: Any, x: Val, fast: float, slow: float, smooth: float, restart: Span) -> Val:
    (fu, fd), (su, sd) = pair(x, ctx.n, fast, slow, restart)
    out = steady(100 * fu / (fu + fd) - 100 * su / (su + sd), finite(x.full(ctx.n)), whole(smooth, "smooth"), span(restart).steps)
    return Val(out, "num", None, None, x.lookback + int(slow) * 10 * 900)


@fn("resistance_band", 'x:num fast:number=6 slow:number=21 smooth:number=4 restart:span=4h', "stateful",
    "The rolling delta with a stiffening pull near 0 and 100, so pinned readings keep counting.",
    "resistance_band(TP)", GAP_NOTE, "number without a unit")
def _band(ctx: Any, x: Val, fast: float, slow: float, smooth: float, restart: Span) -> Val:
    (fu, fd), (su, sd) = pair(x, ctx.n, fast, slow, restart)
    pull = lambda u, d: 0.5 * np.log(np.maximum(u, 1e-12) / np.maximum(d, 1e-12))
    floor = lambda u, d: (np.maximum(u, 1e-3 * (u + d)), np.maximum(d, 1e-3 * (u + d)))  # caps the pull near RSI 0.1 and 99.9
    out = steady(pull(*floor(fu, fd)) - pull(*floor(su, sd)), finite(x.full(ctx.n)), whole(smooth, "smooth"), span(restart).steps)
    return Val(out, "num", None, None, x.lookback + int(slow) * 10 * 900)


def normal_step(x: np.ndarray, bars: int, restart: int = 16) -> np.ndarray:
    """Typical size of one change, from changes before this one only."""
    s = pd.Series(x).dropna()
    out = np.full(len(x), np.nan)
    for pos in np.split(s.index.to_numpy(), np.flatnonzero(np.diff(s.index) > restart + 1) + 1):
        if len(pos) > bars:
            changes = pd.Series(x[pos]).diff()
            out[pos] = np.sqrt(changes.pow(2).ewm(span=bars, min_periods=bars).mean()).shift()
    return out


@fn("move_size", "x:num window:span=10h", "stateful", "The latest change, counted in this asset's own normal changes. -3 is a drop three times its usual size.",
    'move_size(TP, "10h")', OWN + " Missing while the signal has not moved at all.", "normal moves")
def _size(ctx: Any, x: Val, window: Span) -> Val:
    window = span(window)
    data = finite(x.full(ctx.n))
    change = pd.Series(data).dropna().diff().reindex(range(ctx.n)).to_numpy(dtype=float)
    step = normal_step(data, window.steps)
    return Val(change / np.where(step > 1e-12, step, np.nan), "num", None, None, x.lookback + int(window.seconds) * 5)


@lru_cache(maxsize=32)
def _gains(agility):
    # Covariance depends on update number and agility only. Reuse it across wells.
    F = np.array([[1, 1, .5], [0, .94, 1], [0, 0, .85]])
    Q, P = np.diag([1, 1.5, .5]) * agility, np.eye(3)*2.5
    gains = []
    for _ in range(120*96):
        prior = F @ P @ F.T + Q
        k = prior[:,0] / (prior[0,0]+1)
        updated = prior - np.outer(k, prior[0])
        gains.append(k.tolist())
        if np.max(np.abs(updated-P)) < 1e-16:
            break
        P = updated
    return gains


@fn("kalman_speed", "x:num window:span=10h agility:number=0.05 restart:span=4h", "stateful",
    "Direction and speed from a three-state Kalman filter, counted in this asset's own normal changes per reading.",
    "kalman_speed(TP)", GAP_NOTE + " Higher agility turns faster and passes more noise.", "normal moves per reading")
def _speed(ctx: Any, x: Val, window: Span, agility: float, restart: Span) -> Val:
    window = span(window)
    if not 0 < agility <= 10:
        raise CalcError("agility must be above 0 and at most 10")
    data = finite(x.full(ctx.n))
    step = normal_step(data, window.steps, span(restart).steps)
    gains = _gains(float(agility))
    out = np.full(ctx.n, math.nan)
    level = speed = acceleration = 0.
    gap, age, reset = 0, 0, span(restart).steps
    for i, (v, unit) in enumerate(zip(data.tolist(),step.tolist())):
        if v != v:
            gap += 1
            continue
        if gap > reset:
            age = 0
        gap = 0
        if not unit > 1e-12:
            level, speed, acceleration = v, 0., 0.
            continue
        level, speed, acceleration = level + speed + .5*acceleration, .94*speed + acceleration, .85*acceleration
        a,b,c = gains[min(age,len(gains)-1)]
        error = v-level
        level, speed, acceleration = level+a*error, speed+b*error, acceleration+c*error
        out[i] = speed/unit
        age += 1
    return Val(out, "num", None, None, x.lookback + int(window.seconds) * 5)


@fn("rarity", "x:num window:span=30d side:text=both min_coverage:number=0.5", "rolling",
    "How rare the current value is for this asset: 100 means one reading in 100 was this extreme over the window.",
    'rarity(resistance_band(TP), "30d", side="low")', OWN + " Cannot exceed the number of readings in the window.", "one in N readings")
def _rarity(ctx: Any, x: Val, window: Span, side: str, min_coverage: float) -> Val:
    window = span(window)
    if window.steps < 20 or not 0 <= min_coverage <= 1:
        raise CalcError("Rarity needs at least 20 slots and coverage between 0 and 1")
    if side not in ("low", "high", "both"):
        raise CalcError('side must be "low", "high" or "both"')
    r = pd.Series(finite(x.full(ctx.n))).rolling(window.steps, min_periods=max(20, math.ceil(window.steps * min_coverage)))
    low, high = r.rank(method="max"), r.rank(method="max", ascending=False)
    hits = {"low": low, "high": high, "both": 2 * np.minimum(low, high)}[side]
    return Val(np.maximum(r.count() / hits, 1).to_numpy(), "num", None, None, x.lookback + int(window.seconds))


@fn("is_frozen", "x:num window:span=3h", "stateful", "True when valid readings keep arriving but the value has not changed for the whole window.",
    'is_frozen(TP, "3h")', "A gap is not a freeze: use is_stale for a lost signal. Do not use on setpoints or signals that are meant to sit still.", "true/false")
def _frozen(ctx: Any, x: Val, window: Span) -> Val:
    window = span(window)
    s = pd.Series(finite(x.full(ctx.n)))
    w = s.rolling(window.needed(), min_periods=window.needed())
    spread = (w.max() - w.min()).to_numpy()
    return flags(np.where(np.isnan(spread), np.nan, spread == 0), x)


# What each kind of equipment says while it runs, and while it is stopped on purpose. A compressor trip is not planned.
RUNNING = {"MTR": ("FLOW", "FLOWING"), "POC": ("WELL", "PUMPING"), "CMP": ("UNIT", "RUNNING")}
PLANNED = {"MTR": ("FLOW", "SHUT_IN"), "POC": ("WELL", "IDLE"), "TST": ("BT_STATUS", "SHUT IN")}


def status_words(data, down, brief=3, frozen=12, running=None):
    """Every slot has a quality word, even if it has no pressure reading.

    A stopped machine holds still, so the frozen clock only counts while `running` is true. Without `running` it always counts.
    """
    last, repeats, missing = None, 0, 0
    out = []
    for x, planned, on in zip(data, down, [1] * len(data) if running is None else running):
        if planned == 1:
            last, repeats, missing = None, 0, 0
            out.append("EXPECTED_DOWN")
        elif x is None or x != x:
            missing += 1
            last, repeats = None, 0
            out.append("NO_SIGNAL" if missing >= brief else "BRIEF_GAP")
        else:
            missing = 0
            repeats = repeats+1 if last == x and on == 1 else 0
            last = x
            out.append("FROZEN" if repeats >= frozen else "LIVE")
    return np.array(out, dtype=object)


@fn("signal_status", "x:any expected_down:cond brief:span=45m frozen:span=3h running:cond=None", "stateful",
    "Names the signal condition at every step, including missing readings.",
    'signal_status(RPM, False, running=UNIT == "RUNNING")',
    "A planned stop wins. Missing for 45 minutes means no signal. Give running, or a machine that is off reads as a frozen sensor.", "signal word")
def _status(ctx, x, expected_down, brief, frozen, running):
    on = None if running is None else running.full(ctx.n)
    if x.kind != "num":  # a status word or a true/false tag is meant to hold still
        on = np.zeros(ctx.n)
    words = status_words(x.full(ctx.n), expected_down.full(ctx.n), span(brief).steps, span(frozen).steps, on)
    return Val(words, "cat")

import calc.beta_more  # noqa: E402, F401  register additional Beta functions
import calc.beta_attention  # noqa: E402, F401
import calc.partials  # noqa: E402, F401

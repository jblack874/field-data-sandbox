"""Pseudo-RSI and partial derivatives.

Partials compare changes, not levels: over one hour, how far did one stream move for each unit the other moved? The answer comes
from the asset's own recent readings and never looks ahead. Give a third stream as `given` to hold it still while measuring.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from calc.beta import normal_step, span, whole
from calc.functions import finite, fn, longest
from calc.values import CalcError, Span, Val

SHARE = 0.25  # of the window must hold usable readings
TWINS = 0.95  # squared correlation above which two drivers cannot be told apart


def pseudo_rsi(x: np.ndarray, bars: int = 14, restart: int = 16) -> np.ndarray:
    """A 0 to 100 position. Each move pushes it by its size in normal steps, times the room left on that side."""
    step, out = normal_step(x, 40, restart), np.full(len(x), np.nan)
    last, at, seen, gap = math.nan, 50.0, 0, 0
    for i, (v, s) in enumerate(zip(x.tolist(), step.tolist())):
        if v != v:
            gap += 1
            continue
        if gap > restart:
            last, at, seen = math.nan, 50.0, 0
        gap = 0
        if s == s and s > 1e-12 and last == last:
            push = 1 - math.exp(-abs(v - last) / s / bars)
            at += (100 - at) * push if v > last else -at * push
            seen += 1
            if seen >= bars:
                out[i] = at
        last = v
    return out


def change(a: np.ndarray, steps: int) -> np.ndarray:
    out = np.full(len(a), np.nan)
    out[steps:] = a[steps:] - a[:-steps] if steps < len(a) else []
    return out


def fit(y: np.ndarray, x: np.ndarray, z: np.ndarray | None, window: int, steps: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Slope of y against x, slope against z, and the share of y's movement the two explain."""
    d = [change(a, steps) for a in ([y, x] if z is None else [y, x, z])]
    known = np.logical_and.reduce([np.isfinite(a) for a in d])
    s = [pd.Series(np.where(known, a, np.nan)) for a in d]
    need = max(20, math.ceil(window * SHARE))
    cov = lambda a, b: s[a].rolling(window, min_periods=need).cov(s[b], ddof=0).to_numpy(dtype=float)
    yy, xx, xy = cov(0, 0), cov(1, 1), cov(0, 1)
    with np.errstate(all="ignore"):
        if z is None:
            bx, bz = np.where(xx > 1e-12, xy / xx, np.nan), np.zeros(len(y))
            explained = bx * xy / yy
        else:
            zz, yz, xz = cov(2, 2), cov(0, 2), cov(1, 2)
            size = xx * zz - xz ** 2
            apart = (xx > 1e-12) & (zz > 1e-12) & (size > (1 - TWINS) * xx * zz)
            bx, bz = np.where(apart, (xy * zz - yz * xz) / size, np.nan), np.where(apart, (yz * xx - xy * xz) / size, np.nan)
            explained = (bx * xy + bz * yz) / yy
        share = np.where(yy > 1e-12, np.clip(100 * explained, 0, 100), np.nan)
    return bx, bz, np.where(np.isnan(bx), np.nan, share)


def shown(out: np.ndarray, *parts: np.ndarray | None) -> np.ndarray:
    """A missing reading gives a missing result, even though the window behind it still has an answer."""
    return np.where(np.logical_and.reduce([np.isfinite(p) for p in parts if p is not None]), out, np.nan)


def leftover(y: np.ndarray, x: np.ndarray, z: np.ndarray | None, window: int, steps: int) -> np.ndarray:
    """What is left of y's distance from its own average once the other streams' moves are taken out."""
    bx, bz, _ = fit(y, x, z, window, steps)
    parts = [y, x] if z is None else [y, x, z]
    known = np.logical_and.reduce([np.isfinite(a) for a in parts])
    off = []
    for a in parts:
        s = pd.Series(np.where(known, a, np.nan))
        off.append(a - s.rolling(window, min_periods=max(20, math.ceil(window * SHARE))).mean().shift().to_numpy(dtype=float))
    before = lambda b: np.r_[np.nan, b[:-1]]  # slopes from the reading before, so a fault cannot explain itself
    out = off[0] - before(bx) * off[1] - (0 if z is None else before(bz) * off[2])
    return np.where(known, out, np.nan)


def ready(ctx: Any, y: Val, x: Val, given: Val | None, window: Any, step: Any) -> tuple[Any, ...]:
    w, s = span(window), span(step)
    if s.steps >= w.steps:
        raise CalcError("step must be shorter than window")
    data = [None if v is None else finite(v.full(ctx.n)) for v in (y, x, given)]
    back = longest(y, x, *([given] if given is not None else [])) + int(w.seconds) + int(s.seconds)
    return *data, w.steps, s.steps, back


PAIR = "y:num x:num given:num=None window:span=7d step:span=1h"
WHY = "Shows that two streams move together, not that one causes the other. Missing when the second stream does not move, or when x and given move as one."


@fn("pseudo_rsi", "x:num bars:number=14 part:text=level restart:span=4h", "stateful",
    "A 0 to 100 position that gets harder to move near its ends. Each move counts in this asset's own normal steps.",
    "pseudo_rsi(TP, 14)", 'Use part="room" for the partial derivative: the points the next one-step rise would add. A missing reading pauses it, and a gap longer than restart starts it again.', "0 to 100")
def _pseudo(ctx: Any, x: Val, bars: float, part: str, restart: Span) -> Val:
    if part not in ("level", "room"):
        raise CalcError('part must be "level" or "room"')
    n = whole(bars, "bars", 2)
    at = pseudo_rsi(finite(x.full(ctx.n)), n, span(restart).steps)
    return Val(at if part == "level" else (100 - at) / n, lookback=x.lookback + (40 + n * 5) * 900)


@fn("partial", PAIR, "rolling", "How far y moves for each unit x moves, from this asset's own recent changes. Name a third stream as given to hold it still.",
    "partial(TP, CP, given=Q)", WHY, "units of y per unit of x")
def _partial(ctx: Any, y: Val, x: Val, given: Val | None, window: Span, step: Span) -> Val:
    a, b, c, w, s, back = ready(ctx, y, x, given, window, step)
    return Val(shown(fit(a, b, c, w, s)[0], a, b, c), unit=f"{y.unit} per {x.unit}" if y.unit and x.unit else None, lookback=back)


@fn("explained", PAIR, "rolling", "Percent of y's recent movement that x, and given if named, can account for.",
    "explained(TP, CP)", WHY + " Below about 20 the partial is mostly noise.", "percent")
def _explained(ctx: Any, y: Val, x: Val, given: Val | None, window: Span, step: Span) -> Val:
    a, b, c, w, s, back = ready(ctx, y, x, given, window, step)
    return Val(shown(fit(a, b, c, w, s)[2], a, b, c), unit="%", lookback=back)


@fn("leftover", PAIR, "rolling", "The part of y's move that the other streams do not explain, in y's own unit. Near 0 means the usual relationship is holding.",
    "leftover(TP, CP, given=Q)", WHY + " A change that lasts longer than about half the window becomes the new normal.", "unit of y")
def _leftover(ctx: Any, y: Val, x: Val, given: Val | None, window: Span, step: Span) -> Val:
    a, b, c, w, s, back = ready(ctx, y, x, given, window, step)
    return Val(leftover(a, b, c, w, s), unit=y.unit, lookback=back)


def compute_partials(x: np.ndarray, other: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """B34 and B35 for one stream, and B36 to B38 against a second. Matches the formulas in beta_more.json."""
    level = pseudo_rsi(x)
    out = {"B34": level, "B35": (100 - level) / 14}
    if other is not None:
        slope, _, share = fit(x, other, None, 672, 4)
        out |= {"B36": shown(slope, x, other), "B37": shown(share, x, other), "B38": leftover(x, other, None, 672, 4)}
    return out

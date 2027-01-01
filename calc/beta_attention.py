"""The alarm Joe locked on 2027-01-01: distance from the asset's own normal, or the slow RSI, each against its own history.

Limits come from percentiles, not from ranks. With ranks, one big event fills the top of the list and hides the next one
for as long as it stays in the window. Percentiles hardly move, because one event is a small share of 30 days.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from calc.beta import averages, span, steady
from calc.functions import REGISTRY, finite, fn
from calc.values import Span, Val

LIMIT = 1.8


def earlier(x: np.ndarray, steps: int, share: float, points: tuple[float, ...]) -> list[np.ndarray]:
    """Percentiles of the readings before each one. The current reading never sets its own yardstick."""
    r = pd.Series(x).shift().rolling(steps, min_periods=max(20, math.ceil(steps * share)))
    return [r.quantile(p).to_numpy(dtype=float) for p in points]


def distance(x: np.ndarray, steps: int = 672) -> np.ndarray:
    low, middle, high = earlier(x, steps, 0.5, (0.16, 0.5, 0.84))
    spread = (high - low) / 2
    now = pd.Series(x).rolling(4, min_periods=3).mean().to_numpy(dtype=float)
    return np.where(np.isnan(x), np.nan, (now - middle) / np.where(spread > 1e-12, spread, np.nan))


def beyond_usual(y: np.ndarray, steps: int = 2880) -> np.ndarray:
    low, middle, high = earlier(y, steps, 0.25, (0.05, 0.5, 0.95))
    side = np.where(y >= middle, high - middle, middle - low)
    return (y - middle) / np.where(side > 1e-12, side, np.nan)


@fn("distance", "x:num window:span=7d", "rolling",
    "How far the last hour sits from this asset's own normal level. 0 is normal, -3 is three times its usual wander below.",
    'distance(TP, "7d")', "Compares the asset only with its own past. A level that stays changed becomes the new normal after about half the window.", "usual wanders")
def _distance(ctx: Any, x: Val, window: Span) -> Val:
    window = span(window)
    return Val(distance(finite(x.full(ctx.n)), window.steps), lookback=x.lookback + int(window.seconds) + 2700)


@fn("beyond_usual", "x:num window:span=30d", "rolling",
    "Where a value sits in its own history. 1 is the edge of the range that held 90% of its past values, and 2 is twice that far out.",
    'beyond_usual(rsi(TP, 21), "30d")', "Needs a quarter of the window before the first answer. Compares the asset only with its own past.", "1 is the edge of usual")
def _beyond(ctx: Any, x: Val, window: Span) -> Val:
    window = span(window)
    return Val(beyond_usual(finite(x.full(ctx.n)), window.steps), lookback=x.lookback + int(window.seconds))


def compute_attention(x: np.ndarray, slow: np.ndarray | None = None, frozen: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """B31 to B33 for one stream on the 15-minute grid. Matches the formulas in beta_more.json."""
    from types import SimpleNamespace
    ctx = SimpleNamespace(n=len(x))
    if slow is None:
        up, down = averages(x, 21, 16)
        slow = 100 * up / (up + down)
    if frozen is None:
        frozen = REGISTRY["is_frozen"].impl(ctx, Val(x), Span("3h")).data
    (fu, fd), (su, sd) = averages(x, 14, 16), averages(x, 96, 16)
    away = distance(x)
    sides = [np.where(np.isnan(b), np.nan, np.abs(b) >= LIMIT) for b in (beyond_usual(away), beyond_usual(slow))]
    # True OR unknown is true. False AND unknown is false. Otherwise unknown stays unknown.
    either = np.where((sides[0] == 1) | (sides[1] == 1), 1.0, sides[0] + sides[1])
    alive = 1 - frozen
    both = np.where((either == 0) | (alive == 0), 0.0, either * alive)
    alarm = REGISTRY["hold_for"].impl(ctx, Val(both, "bool"), Span("15m"), None).data
    return {"B31": away, "B32": steady(100 * fu / (fu + fd) - 100 * su / (su + sd), x, 4, 16), "B33": alarm}

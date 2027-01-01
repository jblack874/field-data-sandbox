"""The beta momentum functions against a plain second implementation, plus the rules they promise to keep."""
import math

import numpy as np
import pytest

from calc.functions import REGISTRY
from calc.values import Span, Val
import calc.beta  # noqa: F401

NAMES = ["rsi", "rolling_delta", "resistance_band", "move_size", "kalman_speed", "rarity", "is_frozen"]


class Ctx:
    def __init__(self, n):
        self.n = n


def call(name, x, **over):
    entry = REGISTRY[name]
    args = {p: d for p, _, d in entry.params if p != "x"} | {k: Span(v) if k in ("window", "restart") else v for k, v in over.items()}
    return entry.impl(Ctx(len(x)), Val(np.asarray(x, dtype=float)), **args).data


@pytest.fixture
def walk():
    return 100 + np.cumsum(np.random.default_rng(5).normal(0, 1, 4000))


def slow_rsi_parts(x, n):
    """Written the long way on purpose: first n changes averaged, then Wilder's update."""
    d = [b - a for a, b in zip(x, x[1:])]
    out = [None] * n
    g, l = sum(max(v, 0) for v in d[:n]) / n, sum(max(-v, 0) for v in d[:n]) / n
    out.append((g, l))
    for v in d[n:]:
        g, l = (g * (n - 1) + max(v, 0)) / n, (l * (n - 1) + max(-v, 0)) / n
        out.append((g, l))
    return out


def test_rsi_delta_and_band_match_a_second_implementation(walk):
    x = walk[:600].tolist()
    f, s = slow_rsi_parts(x, 6), slow_rsi_parts(x, 21)
    rsi = lambda p: 100 * p[0] / (p[0] + p[1])
    pull = lambda p: math.atanh(rsi(p) / 50 - 1)
    got = {n: call(n, x) for n in ("rolling_delta", "resistance_band")}
    fast = call("rsi", x, bars=6)
    for i in range(6, 600):
        assert fast[i] == pytest.approx(rsi(f[i]))
    for i in range(24, 600):
        last = range(i - 3, i + 1)
        assert got["rolling_delta"][i] == pytest.approx(sum(rsi(f[k]) - rsi(s[k]) for k in last) / 4)
        assert got["resistance_band"][i] == pytest.approx(sum(pull(f[k]) - pull(s[k]) for k in last) / 4)


@pytest.mark.parametrize("name", NAMES)
def test_never_looks_ahead(name, walk):
    assert np.array_equal(call(name, walk)[:2500], call(name, walk[:2500]), equal_nan=True)


@pytest.mark.parametrize("name", NAMES)
def test_units_do_not_matter(name, walk):
    assert np.allclose(call(name, walk), call(name, walk * 6.894757 + 50), equal_nan=True, atol=1e-6)


@pytest.mark.parametrize("name", NAMES[:5])
def test_short_gaps_pause(name, walk):
    y = walk.copy()
    y[np.random.default_rng(2).random(len(y)) < 0.03] = np.nan
    seen = ~np.isnan(y)
    out = call(name, y)
    assert np.isnan(out[~seen]).all()
    assert np.allclose(out[seen], call(name, y[seen]), equal_nan=True)


@pytest.mark.parametrize("name,back", [("rsi", 14), ("rolling_delta", 24), ("resistance_band", 24), ("kalman_speed", 41), ("move_size", 41)])
def test_long_gap_starts_again(name, back, walk):
    y = walk.copy()
    y[1000:1100] = np.nan
    assert int(np.flatnonzero(~np.isnan(call(name, y)[1100:]))[0]) == back


def test_frozen_is_not_the_same_as_missing(walk):
    y = walk.copy()
    y[2000:2100] = y[1999]
    on = np.flatnonzero(call("is_frozen", y) == 1)
    assert (on[0], on[-1]) == (2011, 2099)
    y[2000:2100] = np.nan
    assert not (call("is_frozen", y) == 1).any()


def test_a_flat_signal_gives_no_reading():
    for name in NAMES[:6]:
        assert np.isnan(call(name, np.full(3000, 7.0))[:60]).all()
    assert np.isnan(call("resistance_band", np.full(3000, 7.0))).all()


def test_rarity_counts_honestly():
    r = call("rarity", np.random.default_rng(3).normal(0, 1, 40000), side="low")
    assert 0.8 < np.nanmean(r >= 100) * 100 < 1.2
    assert np.nanmax(r) <= 2880

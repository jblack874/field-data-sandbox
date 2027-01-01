"""Every function the calculation language offers, with the documentation the page shows."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np
import pandas as pd

from calc.values import STEP, CalcError, Span, Val

HOURS = STEP / 3600
REGISTRY: dict[str, "Fn"] = {}
REQUIRED = object()


@dataclass
class Fn:
    name: str
    params: list[tuple[str, str, Any]]  # name, type, default
    behavior: str
    description: str
    example: str
    caution: str
    returns: str
    impl: Callable[..., Val]
    aliases: list[str] = field(default_factory=list)

    @property
    def syntax(self) -> str:
        parts = [p if d is REQUIRED else f"{p}={d!r}" for p, _, d in self.params]
        return f"{self.name}({', '.join(parts)})"

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "syntax": self.syntax, "behavior": self.behavior, "description": self.description,
                "example": self.example, "caution": self.caution, "returns": self.returns, "aliases": self.aliases,
                "library": "Beta" if getattr(self.impl,"__module__","") in {"calc.beta", "calc.beta_more", "calc.beta_attention", "calc.partials"} else "Default",
                "params": [{"name": p, "type": TYPE_TEXT[t], "kind": {"nums": "num", "anys": "any", "group": "any"}.get(t, t.rstrip("?")), "required": d is REQUIRED,
                            "default": None if d is REQUIRED else d} for p, t, d in self.params]}


TYPE_TEXT = {"num": "numeric stream or number", "cond": "true/false stream", "any": "any stream", "span": 'time such as "6h"',
             "number": "one number", "text": "text", "group": "group of wells", "nums": "numeric streams or numbers",
             "anys": "streams or values", "span?": 'time such as "30m" (optional)'}


def fn(name: str, params: str, behavior: str, description: str, example: str, caution: str = "",
       returns: str = "same unit as the input", aliases: str = "") -> Callable:
    """params is like "x:num window:span min_coverage:number=0.75"."""
    parsed = []
    for part in params.split():
        head, _, default = part.partition("=")
        pname, ptype = head.split(":")
        value: Any = REQUIRED
        if default:
            value = None if default == "None" else float(default) if ptype == "number" else default
        parsed.append((pname, ptype, value))

    def wrap(impl: Callable[..., Val]) -> Callable:
        entry = Fn(name, parsed, behavior, description, example, caution, returns, impl, aliases.split())
        for key in [name, *entry.aliases]:
            REGISTRY[key] = entry
        return impl
    return wrap


def finite(a: np.ndarray) -> np.ndarray:
    return np.where(np.isfinite(a), a, np.nan)


def longest(*vals: Any) -> int:
    return max((v.lookback for v in vals if isinstance(v, Val)), default=0)


# ---------------------------------------------------------------- pointwise math

def point(name: str, func: Callable, description: str, example: str, unit: str = "same", caution: str = "", aliases: str = "") -> None:
    def impl(ctx: Any, x: Val) -> Val:
        with np.errstate(all="ignore"):
            out = finite(func(np.asarray(x.full(ctx.n) if not x.scalar else x.data, dtype=float)))
        return Val(float(out) if x.scalar else out, "num", x.unit if unit == "same" else None, None, x.lookback)
    fn(name, "x:num", "pointwise", description, example, caution,
       "same unit as the input" if unit == "same" else "number without a unit", aliases)(impl)


point("abs", np.abs, "Size of a value, ignoring its sign.", "abs(TP - CP)")
point("sqrt", np.sqrt, "Square root.", "sqrt(MDP * MP)", "none", "Negative inputs give a missing value.")
point("exp", np.exp, "e raised to the value.", "exp(X)", "none", "Grows very fast. Results too large to hold become missing.")
point("log", np.log, "Natural logarithm.", "log(Q)", "none", "Zero and negative inputs give a missing value.", "ln")
point("log10", np.log10, "Base-10 logarithm.", "log10(Q)", "none", "Zero and negative inputs give a missing value.")
point("floor", np.floor, "Rounds down to a whole number.", "floor(FILL)")
point("ceil", np.ceil, "Rounds up to a whole number.", "ceil(FILL)")
point("sign", np.sign, "1 for positive, 0 for zero, -1 for negative.", "sign(delta(TP, \"1h\"))", "none")


def _digits(kind: Callable) -> Callable:
    def impl(ctx: Any, x: Val, digits: float) -> Val:
        scale = 10.0 ** int(digits)
        out = finite(kind(np.asarray(x.data, dtype=float) * scale) / scale)
        return Val(float(out) if x.scalar else out, "num", x.unit, None, x.lookback)
    return impl


fn("round", "x:num digits:number=0", "pointwise", "Rounds to a number of decimals. Changes the value itself, not just how it is shown.",
   "round(DP, 2)", "Values exactly halfway go to the nearest even digit.")(_digits(np.round))
fn("trunc", "x:num digits:number=0", "pointwise", "Cuts off decimals without rounding. Changes the value itself, not just how it is shown.",
   "trunc(DP, 1)", "This is separate from the chart's axis limits and from display decimals.", aliases="truncate")(_digits(np.trunc))


def _spread(ctx: Any, vals: tuple[Val, ...]) -> tuple[list[np.ndarray], bool]:
    flat = all(v.scalar for v in vals)
    return [np.asarray(v.data, dtype=float) if flat else v.full(ctx.n) for v in vals], flat


def _wrap(out: Any, flat: bool, unit: str | None, *vals: Val) -> Val:
    return Val(float(out) if flat else out, "num", unit, None, longest(*vals))


@fn("min", "*values:nums", "pointwise", "Smallest of several values at each time.", "min(TP, CP)", "Missing if any input is missing.")
def _min(ctx: Any, *values: Val) -> Val:
    parts, flat = _spread(ctx, values)
    return _wrap(np.minimum.reduce(parts), flat, _first_unit(values), *values)


@fn("max", "*values:nums", "pointwise", "Largest of several values at each time.", "max(0, QBASE - Q)", "Missing if any input is missing.")
def _max(ctx: Any, *values: Val) -> Val:
    parts, flat = _spread(ctx, values)
    return _wrap(np.maximum.reduce(parts), flat, _first_unit(values), *values)


def _first_unit(values: Any) -> str | None:
    return next((v.unit for v in values if v.unit), None)


@fn("pow", "x:num power:num", "pointwise", "Raises a value to a power. Same as x ** power.", "pow(RPM, 2)", returns="number without a unit")
def _pow(ctx: Any, x: Val, power: Val) -> Val:
    (a, b), flat = _spread(ctx, (x, power))
    with np.errstate(all="ignore"):
        return _wrap(finite(np.power(a, b)), flat, None, x, power)


@fn("clip", "x:num low:num high:num", "pointwise", "Holds a value between two limits.", "clip(FILL, 0, 100)")
def _clip(ctx: Any, x: Val, low: Val, high: Val) -> Val:
    (a, b, c), flat = _spread(ctx, (x, low, high))
    return _wrap(np.minimum(np.maximum(a, b), c), flat, x.unit, x, low, high)


@fn("safe_div", "top:num bottom:num otherwise:number=None", "pointwise",
    "Divides, and gives a missing value instead of an error when the bottom is zero.", "safe_div(DIS + PATM, SUC + PATM)",
    "Set otherwise=0 only when zero is truly the right answer.", "ratio of the two units")
def _safe_div(ctx: Any, top: Val, bottom: Val, otherwise: float | None) -> Val:
    (a, b), flat = _spread(ctx, (top, bottom))
    with np.errstate(all="ignore"):
        out = np.where(b == 0, np.nan if otherwise is None else otherwise, a / np.where(b == 0, 1, b))
    out = np.where(np.isnan(a) | np.isnan(b), np.nan, finite(out))
    return _wrap(out, flat, None if top.unit == bottom.unit or bottom.unit else top.unit, top, bottom)


@fn("between", "x:num low:num high:num", "pointwise", "True when a value is inside two limits, including the limits.",
    "between(TP, 150, 200)", returns="true/false")
def _between(ctx: Any, x: Val, low: Val, high: Val) -> Val:
    a, b, c = (v.full(ctx.n) for v in (x, low, high))
    out = np.where(np.isnan(a) | np.isnan(b) | np.isnan(c), np.nan, (a >= b) & (a <= c))
    return Val(out, "bool", None, None, longest(x, low, high), {"kind": "between", "x": x, "low": low, "high": high})


# ---------------------------------------------------------------- rolling windows

WINDOW = "x:num window:span min_coverage:number=0.75"
WINDOW_NOTE = "Looks back over the window, up to and including the current reading. Missing unless 75% of the window has data; change that with min_coverage."


def need(span: Span, coverage: float, least: int = 1) -> int:
    if not 0 <= coverage <= 1:
        raise CalcError("min_coverage must be between 0 and 1")
    return max(least, math.ceil(span.steps * coverage - 1e-9))


def rolled(x: np.ndarray, span: Span, coverage: float, least: int = 1) -> Any:
    # A window with fewer slots than the minimum can never fill, so it is always missing.
    least = need(span, coverage, least)
    return pd.Series(finite(x)).rolling(max(span.steps, least), min_periods=least)


def window(name: str, func: Callable, description: str, example: str, unit: str = "same", least: int = 1,
           caution: str = "", aliases: str = "") -> None:
    def impl(ctx: Any, x: Val, window: Span, min_coverage: float) -> Val:
        if window.steps < least:
            raise CalcError(f'{name} needs a window of at least {least} readings, and "{window.text}" is shorter', None, "", "Limit")
        out = finite(func(rolled(x.full(ctx.n), window, min_coverage, least)).to_numpy())
        units = {"same": x.unit, "none": None, "square": f"{x.unit}²" if x.unit else None}
        return Val(out, "num", units[unit], None, x.lookback + int(window.seconds))
    fn(name, WINDOW, "rolling", description, example, caution or WINDOW_NOTE,
       {"same": "same unit as the input", "none": "number without a unit", "square": "unit squared"}[unit], aliases)(impl)


window("rolling_avg", lambda r: r.mean(), "Average over a trailing window.", 'rolling_avg(TP, "6h")',
       caution="A longer window is smoother but reacts later. " + WINDOW_NOTE, aliases="moving_average sma rolling_mean")
window("rolling_median", lambda r: r.median(), "Middle value over a trailing window. Shrugs off spikes better than an average.", 'rolling_median(FILL, "6h")')
window("rolling_min", lambda r: r.min(), "Lowest value over a trailing window.", 'rolling_min(OILP, "24h")')
window("rolling_max", lambda r: r.max(), "Highest value over a trailing window.", 'rolling_max(VIB, "24h")')
window("rolling_sum", lambda r: r.sum(), "Sum of the readings in a trailing window.", 'rolling_sum(X, "24h")',
       caution="Adds readings, not volumes. Use integrate_rate to turn a rate into a volume. " + WINDOW_NOTE)
window("rolling_std", lambda r: r.std(), "Standard deviation over a trailing window: how much a signal scatters.", 'rolling_std(MP, "6h")', least=2)
window("rolling_var", lambda r: r.var(), "Variance over a trailing window.", 'rolling_var(X, "24h")', "square", 2)
window("rolling_range", lambda r: r.max() - r.min(), "Highest minus lowest over a trailing window.", 'rolling_range(MP, "24h")')
window("rolling_iqr", lambda r: r.quantile(0.75) - r.quantile(0.25), "Spread of the middle half of the readings.", 'rolling_iqr(X, "24h")')


@fn("rolling_percentile", "x:num percent:number window:span min_coverage:number=0.75", "rolling",
    "Value that a given percent of the window's readings fall below.", 'rolling_percentile(X, 95, "24h")', WINDOW_NOTE)
def _percentile(ctx: Any, x: Val, percent: float, window: Span, min_coverage: float) -> Val:
    if not 0 <= percent <= 100:
        raise CalcError("The percent must be between 0 and 100")
    return Val(rolled(x.full(ctx.n), window, min_coverage).quantile(percent / 100).to_numpy(), "num", x.unit, None, x.lookback + int(window.seconds))


@fn("rolling_mad", WINDOW, "rolling", "Median distance from the window's median. A spread measure that ignores spikes.", 'rolling_mad(X, "24h")', WINDOW_NOTE)
def _mad(ctx: Any, x: Val, window: Span, min_coverage: float) -> Val:
    a, n = finite(x.full(ctx.n)), window.steps
    padded = np.concatenate([np.full(n - 1, np.nan), a])
    view = np.lib.stride_tricks.sliding_window_view(padded, n)
    out, enough = np.full(ctx.n, np.nan), need(window, min_coverage)
    block = max(1, 2_000_000 // n)  # keeps memory small for long windows
    for i in range(0, ctx.n, block):
        part = view[i:i + block]
        ok = np.isfinite(part).sum(axis=1) >= enough
        if ok.any():
            part = part[ok]
            middle = np.nanmedian(part, axis=1, keepdims=True)
            out[i:i + block][ok] = np.nanmedian(np.abs(part - middle), axis=1)
    return Val(out, "num", x.unit, None, x.lookback + int(window.seconds))


@fn("rolling_count", "x:any window:span", "rolling", "How many valid readings the window holds.", 'rolling_count(TP, "24h")', returns="count")
def _count(ctx: Any, x: Val, window: Span) -> Val:
    out = pd.Series(known(ctx, x).astype(float)).rolling(window.steps, min_periods=0).sum().to_numpy()
    return Val(np.round(out), "num", None, None, x.lookback + int(window.seconds))


@fn("rolling_rms", WINDOW, "rolling", "Root mean square over a trailing window. Common for vibration.", 'rolling_rms(VIB, "6h")', WINDOW_NOTE)
def _rms(ctx: Any, x: Val, window: Span, min_coverage: float) -> Val:
    out = np.sqrt(np.maximum(rolled(x.full(ctx.n) ** 2, window, min_coverage).mean().to_numpy(), 0))
    return Val(out, "num", x.unit, None, x.lookback + int(window.seconds))


@fn("rolling_zscore", WINDOW, "rolling", "How many standard deviations the current value sits from the window's average.",
    'rolling_zscore(VIB, "24h")', "The current reading is part of its own window, which pulls large spikes in a little. Missing when the signal is flat.",
    "standard deviations")
def _zscore(ctx: Any, x: Val, window: Span, min_coverage: float) -> Val:
    a = x.full(ctx.n)
    r = rolled(a, window, min_coverage, 2)
    mean, std = r.mean().to_numpy(), r.std().to_numpy()
    flat = std <= 1e-9 * np.maximum(1, np.abs(mean))
    with np.errstate(all="ignore"):
        return Val(np.where(flat, np.nan, (a - mean) / np.where(flat, 1, std)), "num", None, None, x.lookback + int(window.seconds))


@fn("rolling_cv", WINDOW, "rolling", "Standard deviation as a share of the average.", 'rolling_cv(Q, "24h")',
    "Meaningless when the average is near zero. " + WINDOW_NOTE, "ratio")
def _cv(ctx: Any, x: Val, window: Span, min_coverage: float) -> Val:
    r = rolled(x.full(ctx.n), window, min_coverage, 2)
    mean = np.abs(r.mean().to_numpy())
    with np.errstate(all="ignore"):
        return Val(finite(np.where(mean == 0, np.nan, r.std().to_numpy() / mean)), "num", None, None, x.lookback + int(window.seconds))


@fn("rolling_slope", WINDOW, "rolling", "Slope of the best straight line through the window.", 'rolling_slope(Q, "24h")',
    "A straight line hides cycles shorter than the window. " + WINDOW_NOTE, "input unit per hour")
def _slope(ctx: Any, x: Val, window: Span, min_coverage: float) -> Val:
    a = finite(x.full(ctx.n))
    ok = np.isfinite(a)
    t = (np.arange(ctx.n) - ctx.n / 2) * HOURS
    base = np.nanmean(a) if ok.any() else 0.0
    y, tt = np.where(ok, a - base, 0.0), np.where(ok, t, 0.0)

    def total(v: np.ndarray) -> np.ndarray:
        c = np.concatenate([[0.0], np.cumsum(v)])
        end = np.arange(1, ctx.n + 1)
        return c[end] - c[np.maximum(end - window.steps, 0)]
    count, st, sy, stt, sty = (total(v) for v in (ok.astype(float), tt, y, tt * tt, tt * y))
    bottom = count * stt - st * st
    enough = (count >= need(window, min_coverage, 2)) & (bottom > 1e-9)
    out = np.where(enough, (count * sty - st * sy) / np.where(enough, bottom, 1), np.nan)
    return Val(out, "num", f"{x.unit}/h" if x.unit else None, None, x.lookback + int(window.seconds))


def _pair(ctx: Any, x: Val, y: Val, window: Span, min_coverage: float) -> tuple[Any, Any, Any]:
    a, b = finite(x.full(ctx.n)), finite(y.full(ctx.n))
    both = np.isfinite(a) & np.isfinite(b)
    a, b = np.where(both, a, np.nan), np.where(both, b, np.nan)
    a, b = a - (np.nanmean(a) if both.any() else 0), b - (np.nanmean(b) if both.any() else 0)
    ra, rb = rolled(a, window, min_coverage, 2), rolled(b, window, min_coverage, 2)
    n = pd.Series(both.astype(float)).rolling(window.steps, min_periods=0).sum().to_numpy()
    product = rolled(a * b, window, min_coverage, 2).mean().to_numpy()
    with np.errstate(all="ignore"):
        cov = (product - ra.mean().to_numpy() * rb.mean().to_numpy()) * n / (n - 1)
    return cov, ra.std().to_numpy(), rb.std().to_numpy()


PAIR = "x:num y:num window:span min_coverage:number=0.75"


@fn("rolling_cov", PAIR, "rolling", "How two signals move together, in the units of both.", 'rolling_cov(Q, FILL, "24h")', WINDOW_NOTE, "product of both units")
def _cov(ctx: Any, x: Val, y: Val, window: Span, min_coverage: float) -> Val:
    return Val(finite(_pair(ctx, x, y, window, min_coverage)[0]), "num", None, None, longest(x, y) + int(window.seconds))


@fn("rolling_corr", PAIR, "rolling", "Correlation of two signals, from -1 to 1.", 'rolling_corr(Q, FILL, "24h")',
    "Moving together does not mean one causes the other. Missing when either signal is flat.", "-1 to 1")
def _corr(ctx: Any, x: Val, y: Val, window: Span, min_coverage: float) -> Val:
    cov, sx, sy = _pair(ctx, x, y, window, min_coverage)
    flat = (sx <= 1e-9) | (sy <= 1e-9)
    with np.errstate(all="ignore"):
        out = np.where(flat, np.nan, cov / np.where(flat, 1, sx * sy))
    return Val(finite(np.clip(out, -1, 1)), "num", None, None, longest(x, y) + int(window.seconds))


# ---------------------------------------------------------------- change over time

def shifted(a: np.ndarray, k: int) -> np.ndarray:
    out = np.full(len(a), np.nan) if a.dtype != object else np.full(len(a), None, dtype=object)
    if k < len(a):
        out[k:] = a[:len(a) - k]
    return out


LAG_NOTE = "Missing when there is no reading exactly that long ago."


@fn("lag", "x:any window:span", "time series", "The value from a given time ago.", 'lag(TP, "6h")', LAG_NOTE)
def _lag(ctx: Any, x: Val, window: Span) -> Val:
    return Val(shifted(x.full(ctx.n), window.steps), x.kind, x.unit, None, x.lookback + int(window.seconds))


def _change(ctx: Any, x: Val, window: Span) -> np.ndarray:
    a = x.full(ctx.n)
    return a - shifted(a, window.steps)


def difference_unit(unit: str | None) -> str | None:
    return {"PSIG": "psi", "PSIA": "psi", "degF": "delta degF", "%": "percentage points"}.get(unit or "", unit)


@fn("delta", "x:num window:span", "time series", "Change since a given time ago. Negative means it fell.", 'delta(TP, "1h")', LAG_NOTE)
def _delta(ctx: Any, x: Val, window: Span) -> Val:
    return Val(_change(ctx, x, window), "num", difference_unit(x.unit), None, x.lookback + int(window.seconds))


@fn("abs_delta", "x:num window:span", "time series", "Size of the change since a given time ago, ignoring direction.", 'abs_delta(DP, "1h")', LAG_NOTE)
def _abs_delta(ctx: Any, x: Val, window: Span) -> Val:
    return Val(np.abs(_change(ctx, x, window)), "num", difference_unit(x.unit), None, x.lookback + int(window.seconds))


@fn("pct_change", "x:num window:span", "time series", "Percent change since a given time ago.", 'pct_change(Q, "24h")',
    "Relative to the earlier value. Missing when the earlier value was zero.", "percent")
def _pct(ctx: Any, x: Val, window: Span) -> Val:
    before = shifted(x.full(ctx.n), window.steps)
    with np.errstate(all="ignore"):
        out = np.where(before == 0, np.nan, 100 * (x.full(ctx.n) - before) / np.abs(np.where(before == 0, 1, before)))
    return Val(finite(out), "num", "%", None, x.lookback + int(window.seconds))


@fn("rate_of_change", "x:num window:span", "time series", "Average change per hour over a given time.", 'rate_of_change(DT, "1h")', LAG_NOTE, "input unit per hour")
def _roc(ctx: Any, x: Val, window: Span) -> Val:
    unit = difference_unit(x.unit)
    return Val(_change(ctx, x, window) / (window.seconds / 3600), "num", f"{unit}/h" if unit else None, None, x.lookback + int(window.seconds))


@fn("ema", "x:num window:span", "stateful", "Smoothing that weights recent readings most. The window is the time constant.", 'ema(TP, "6h")',
    "Starts at the first valid reading. A missing reading gives a missing result and the memory fades across the gap.", aliases="exp_avg")
def _ema(ctx: Any, x: Val, window: Span) -> Val:
    keep, value, gap, out = math.exp(-1 / window.steps), None, 0, []
    for v in finite(x.full(ctx.n)).tolist():
        gap += 1
        if v == v:
            weight = keep ** gap
            value = v if value is None else weight * value + (1 - weight) * v
            gap = 0
            out.append(value)
        else:
            out.append(math.nan)
    return Val(np.array(out, dtype=float), "num", x.unit, None, x.lookback + int(window.seconds) * 5)


def _areas(ctx: Any, x: Val, window: Span, min_coverage: float) -> tuple[np.ndarray, np.ndarray]:
    """Trapezoid area in unit-hours and hours covered. Only joins neighboring readings, so gaps are never bridged."""
    a = finite(x.full(ctx.n))
    area = np.concatenate([[np.nan], (a[1:] + a[:-1]) / 2 * HOURS])
    r = pd.Series(area).rolling(window.steps, min_periods=need(window, min_coverage))
    covered = pd.Series(np.isfinite(area).astype(float)).rolling(window.steps, min_periods=0).sum().to_numpy() * HOURS
    return r.sum().to_numpy(), covered


@fn("time_weighted_avg", WINDOW, "rolling", "Average weighted by elapsed time, joining readings with straight lines.",
    'time_weighted_avg(Q, "24h")', "Gaps are left out, not bridged. " + WINDOW_NOTE, aliases="twa")
def _twa(ctx: Any, x: Val, window: Span, min_coverage: float) -> Val:
    total, hours = _areas(ctx, x, window, min_coverage)
    with np.errstate(all="ignore"):
        return Val(finite(total / hours), "num", x.unit, None, x.lookback + int(window.seconds))


@fn("integrate_rate", "x:num window:span per:text min_coverage:number=0.75", "cumulative", 'Turns a rate into a volume over a window. per is the rate\'s time unit: "minute", "hour" or "day".',
    'integrate_rate(Q, "24h", "day")', "An estimate from trapezoids between neighboring readings. Gaps add nothing, so a window with gaps reads low.", "volume")
def _integrate(ctx: Any, x: Val, window: Span, per: str, min_coverage: float) -> Val:
    hours = {"minute": 1 / 60, "hour": 1, "day": 24}.get(per)
    if hours is None:
        raise CalcError(f'"{per}" is not a rate unit', None, 'Use "minute", "hour" or "day".', "Syntax")
    unit = "MCF" if x.unit == "MCF/D" and per == "day" else None
    return Val(_areas(ctx, x, window, min_coverage)[0] / hours, "num", unit, None, x.lookback + int(window.seconds))


@fn("cumulative_sum", "x:num", "cumulative", "Running total of readings from the start of the data.", "cumulative_sum(X)",
    "Depends on where the data starts. Missing readings add nothing and show as missing.")
def _cumsum(ctx: Any, x: Val) -> Val:
    a = finite(x.full(ctx.n))
    return Val(np.where(np.isnan(a), np.nan, np.cumsum(np.nan_to_num(a))), "num", x.unit, None, ctx.n * STEP)


@fn("resample", "x:num window:span", "aggregating", "Average of the last finished block of time, held until the next block finishes.",
    'resample(Q, "1h")', "Blocks count from midnight. Uses only finished blocks, so it never looks ahead.")
def _resample(ctx: Any, x: Val, window: Span) -> Val:
    return _blocks(ctx, x, int(window.seconds), 0)


def _blocks(ctx: Any, x: Val, size: int, offset: int) -> Val:
    block = (ctx.times - offset) // size
    means = pd.Series(finite(x.full(ctx.n))).groupby(block).mean()
    out = pd.Series(block - 1).map(means).to_numpy(dtype=float)
    return Val(out, "num", x.unit, None, x.lookback + 2 * size)


@fn("previous_contract_day", "x:num contract_hour:number=9", "aggregating", "Average of the last finished contract day, 09:00 to 09:00 unless changed.",
    "previous_contract_day(Q)", "The contract hour can differ by station.")
def _contract(ctx: Any, x: Val, contract_hour: float) -> Val:
    return _blocks(ctx, x, 86400, int(contract_hour) * 3600)


# ---------------------------------------------------------------- data quality

def known(ctx: Any, x: Val) -> np.ndarray:
    a = x.full(ctx.n)
    return np.array([v is not None for v in a]) if a.dtype == object else ~np.isnan(a)


def flags(mask: Any, *vals: Val, trace: dict | None = None) -> Val:
    return Val(np.asarray(mask, dtype=float), "bool", None, None, longest(*vals), trace)


@fn("coverage", "x:any window:span", "rolling", "Share of the window that has valid readings, from 0 to 1.", 'coverage(TP, "24h")',
    "Time before the data starts counts as missing.", "0 to 1")
def _coverage(ctx: Any, x: Val, window: Span) -> Val:
    out = np.round(pd.Series(known(ctx, x).astype(float)).rolling(window.steps, min_periods=0).sum().to_numpy()) / window.steps
    return Val(out, "num", None, None, x.lookback + int(window.seconds))


@fn("age", "x:any", "stateful", "Seconds since the last valid reading. Zero when the current reading is valid.", "age(TP)", returns="seconds")
def _age(ctx: Any, x: Val) -> Val:
    last = pd.Series(np.where(known(ctx, x), np.arange(ctx.n), np.nan)).ffill().to_numpy()
    return Val((np.arange(ctx.n) - last) * STEP, "num", "s", None, x.lookback)


@fn("is_stale", "x:any limit:span", "stateful", "True when the last valid reading is older than a limit.", 'is_stale(TP, "30m")',
    "Never unknown: with no reading at all, it is true.", "true/false")
def _stale(ctx: Any, x: Val, limit: Span) -> Val:
    old = _age(ctx, x).data
    return flags(np.isnan(old) | (old > limit.seconds), x, trace={"kind": "test", "text": f"has had no valid reading for more than {limit.text}", "off": f"has a reading from the last {limit.text}", "x": x})


@fn("is_missing", "x:any", "pointwise", "True when there is no valid reading.", "is_missing(TP)", returns="true/false")
def _missing(ctx: Any, x: Val) -> Val:
    return flags(~known(ctx, x), x, trace={"kind": "test", "text": "has no valid reading", "off": "has a valid reading", "x": x})


@fn("is_valid", "x:any", "pointwise", "True when there is a valid reading.", "is_valid(TP)", returns="true/false")
def _valid(ctx: Any, x: Val) -> Val:
    return flags(known(ctx, x), x, trace={"kind": "test", "text": "has a valid reading", "off": "has no valid reading", "x": x})


@fn("is_finite", "x:num", "pointwise", "True when a reading is an ordinary number: not missing and not infinite.", "is_finite(TP)", returns="true/false")
def _finite(ctx: Any, x: Val) -> Val:
    return flags(np.isfinite(x.full(ctx.n)), x, trace={"kind": "test", "text": "is an ordinary number", "off": "is missing or infinite", "x": x})


# ---------------------------------------------------------------- conditions and events

@fn("IF", "condition:cond then:any otherwise:any", "pointwise", "Picks one of two values at each time.", 'IF(WELL == "PUMPING", FILL, 0)',
    "Missing when the condition is unknown.", aliases="where")
def _if(ctx: Any, condition: Val, then: Val, otherwise: Val) -> Val:
    kinds = {"num" if v.kind == "num" else "bool" if v.kind == "bool" else "cat" for v in (then, otherwise)}
    if len(kinds) > 1:
        raise CalcError("Both results of IF must be the same type", None, "", "Type")
    c, a, b, kind = condition.full(ctx.n), then.full(ctx.n), otherwise.full(ctx.n), kinds.pop()
    out = np.where(c == 1, a, b)
    out[np.isnan(c)] = None if kind == "cat" else np.nan
    return Val(out, kind, then.unit or otherwise.unit, None, longest(condition, then, otherwise))


@fn("coalesce", "*values:anys", "pointwise", "The first value that is not missing.", "coalesce(TP, rolling_avg(TP, \"1h\"))",
    "Fills gaps with something else, so say so in the output name.")
def _coalesce(ctx: Any, *values: Val) -> Val:
    if len({v.kind for v in values}) > 1:
        raise CalcError("All values in coalesce must be the same type", None, "", "Type")
    out = values[0].full(ctx.n).copy()
    for v in values[1:]:
        gap = np.array([o is None for o in out]) if out.dtype == object else np.isnan(out)
        out[gap] = v.full(ctx.n)[gap]
    return Val(out, values[0].kind, _first_unit(values), None, longest(*values))


def _edge(up: bool) -> Callable:
    def impl(ctx: Any, condition: Val) -> Val:
        now, before = condition.full(ctx.n), shifted(condition.full(ctx.n), 1)
        out = (now == (1 if up else 0)) & (before == (0 if up else 1))
        return flags(np.where(np.isnan(now) | np.isnan(before), np.nan, out), condition,
                     trace={"kind": "test", "text": "just became true" if up else "just became false", "off": "did not just change that way", "x": condition})
    return impl


EDGE_NOTE = "Unknown when either reading is missing, so a gap never creates an event."
fn("rising_edge", "condition:cond", "event", "True only at the reading where a condition becomes true.", "rising_edge(FILL < 70)", EDGE_NOTE, "true/false")(_edge(True))
fn("falling_edge", "condition:cond", "event", "True only at the reading where a condition stops being true.", 'falling_edge(UNIT == "RUNNING")', EDGE_NOTE, "true/false")(_edge(False))


@fn("changed", "x:any", "event", "True at the reading where a value differs from the one before.", "changed(WELL)", EDGE_NOTE, "true/false")
def _changed(ctx: Any, x: Val) -> Val:
    now, ok = x.full(ctx.n), known(ctx, x)
    before, ok_before = shifted(now, 1), np.concatenate([[False], ok[:-1]])
    return flags(np.where(ok & ok_before, now != before, np.nan), x, trace={"kind": "test", "text": "just changed", "off": "did not just change", "x": x})


@fn("duration", "condition:cond window:span min_coverage:number=0.75", "rolling", "Hours a condition was true during a trailing window.",
    'duration(FILL < 70, "24h")', "Each true reading counts as 15 minutes. Unknown readings are not counted.", "hours")
def _duration(ctx: Any, condition: Val, window: Span, min_coverage: float) -> Val:
    return Val(rolled(condition.full(ctx.n), window, min_coverage).sum().to_numpy() * HOURS, "num", "h", None, condition.lookback + int(window.seconds))


@fn("rolling_true_fraction", "condition:cond window:span min_coverage:number=0.75", "rolling", "Share of known readings where a condition was true, from 0 to 1.",
    'rolling_true_fraction(UNIT == "RUNNING", "24h")', "Unknown readings are left out of both sides.", "0 to 1")
def _fraction(ctx: Any, condition: Val, window: Span, min_coverage: float) -> Val:
    return Val(rolled(condition.full(ctx.n), window, min_coverage).mean().to_numpy(), "num", None, None, condition.lookback + int(window.seconds))


@fn("rolling_event_count", "events:cond window:span", "rolling", "How many times an event happened during a trailing window.",
    'rolling_event_count(rising_edge(FILL < 70), "24h")', "Give it an edge such as rising_edge(...), or it counts every true reading.", "count")
def _events(ctx: Any, events: Val, window: Span) -> Val:
    out = pd.Series((events.full(ctx.n) == 1).astype(float)).rolling(window.steps, min_periods=0).sum().to_numpy()
    return Val(np.round(out), "num", None, None, events.lookback + int(window.seconds))


@fn("elapsed_since", "event:cond", "stateful", "Hours since an event last happened.", "elapsed_since(rising_edge(FILL < 70))",
    "Missing until the first event.", "hours")
def _elapsed(ctx: Any, event: Val) -> Val:
    last = pd.Series(np.where(event.full(ctx.n) == 1, np.arange(ctx.n), np.nan)).ffill().to_numpy()
    return Val((np.arange(ctx.n) - last) * HOURS, "num", "h", None, event.lookback)


@fn("consecutive_count", "condition:cond", "stateful", "How many readings in a row a condition has been true.", "consecutive_count(FILL < 70)",
    "An unknown reading resets it and shows as missing.", "count")
def _streak(ctx: Any, condition: Val) -> Val:
    run, out = 0, []
    for v in condition.full(ctx.n).tolist():
        run = run + 1 if v == 1 else 0
        out.append(run if v == v else math.nan)
    return Val(np.array(out, dtype=float), "num", None, None, condition.lookback)


@fn("hold_for", "condition:cond enter_for:span clear_for:span?=None gaps:text=pause", "stateful", "True once a condition has lasted long enough.",
    'hold_for(FILL < 70, "30m")', '"30m" needs readings at 0, 15 and 30 minutes. A missing reading pauses the clock. Use gaps="restart" to start over.', "true/false")
def _hold(ctx: Any, condition: Val, enter_for: Span, clear_for: Span | None, gaps: str = "pause") -> Val:
    if gaps not in ("pause", "restart"):
        raise CalcError("Set gaps to pause or restart")
    on, off = enter_for.needed(), clear_for.needed() if clear_for else 1
    state, up, down, out, ups = False, 0, 0, [], []
    for v in condition.full(ctx.n).tolist():
        if v != v:
            if gaps == "restart":
                up = down = 0
            out.append(math.nan)
        else:
            up, down = (up + 1, 0) if v == 1 else (0, down + 1)
            if not state and up >= on:
                state = True
            elif state and down >= off:
                state = False
            out.append(float(state))
        ups.append(up)
    return Val(np.array(out), "bool", None, None, condition.lookback + int(enter_for.seconds),
               {"kind": "hold", "x": condition, "enter_for": enter_for, "clear_for": clear_for, "up": ups})


@fn("debounce", "condition:cond window:span", "stateful", "Ignores changes that do not last. Works in both directions.",
    'debounce(WELL == "PUMPING", "2obs")', 'Use "2obs" to count readings instead of time. Unknown until a value has lasted long enough.', "true/false")
def _debounce(ctx: Any, condition: Val, window: Span) -> Val:
    limit, state, last, run, out = window.needed(), math.nan, None, 0, []
    for v in condition.full(ctx.n).tolist():
        if v != v:
            last, run = None, 0
            out.append(math.nan)
            continue
        run = run + 1 if v == last else 1
        last = v
        if run >= limit:
            state = v
        out.append(state)
    return Val(np.array(out, dtype=float), "bool", None, None, condition.lookback + int(window.seconds),
               {"kind": "test", "text": f"has held for {window.text}", "off": f"has not held for {window.text}", "x": condition})


@fn("hysteresis", "x:num enter:num clear:num direction:text=high enter_for:span?=None clear_for:span?=None initial:text=unknown gaps:text=pause", "stateful",
    "Turns on past one limit and off past another, so a value near a limit cannot chatter. Between the limits (the deadband) it keeps its last answer.",
    'hysteresis(DP_DEV, enter=25, clear=20, direction="high", enter_for="30m", clear_for="1h")',
    'Unknown until a value first passes one of the limits for long enough. Set initial="clear" to start as off. Gaps pause both timers. Use gaps="restart" to restart.',
    "true/false")
def _hysteresis(ctx: Any, x: Val, enter: Val, clear: Val, direction: str, enter_for: Span | None, clear_for: Span | None, initial: str, gaps: str = "pause") -> Val:
    if gaps not in ("pause","restart"):
        raise CalcError("Set gaps to pause or restart")
    if direction not in ("high", "low"):
        raise CalcError(f'direction must be "high" or "low", not "{direction}"', None, "", "Syntax")
    if initial not in ("unknown", "clear", "active"):
        raise CalcError('initial must be "unknown", "clear" or "active"', None, "", "Syntax")
    high = direction == "high"
    if enter.scalar and clear.scalar and (enter.data < clear.data if high else enter.data > clear.data):
        raise CalcError(f"The enter limit must be {'at or above' if high else 'at or below'} the clear limit when direction is \"{direction}\"",
                        None, "Swap the two limits or change the direction.", "Limit")
    on, off = enter_for.needed() if enter_for else 1, clear_for.needed() if clear_for else 1
    state = {"unknown": None, "clear": False, "active": True}[initial]
    up = down = 0
    out, ups, downs = [], [], []
    for v, e, c in zip(x.full(ctx.n).tolist(), enter.full(ctx.n).tolist(), clear.full(ctx.n).tolist()):
        if v != v or e != e or c != c:
            if gaps == "restart":
                up = down = 0
            out.append(math.nan)
        else:
            entering, clearing = (v >= e, v <= c) if high else (v <= e, v >= c)
            up, down = (up + 1, 0) if entering else (0, down + 1) if clearing else (0, 0)
            if state is not True and up >= on:
                state = True
            elif state is not False and down >= off:
                state = False
            out.append(math.nan if state is None else float(state))
        ups.append(up)
        downs.append(down)
    return Val(np.array(out, dtype=float), "bool", None, None, longest(x, enter, clear) + int(max(on, off) * STEP),
               {"kind": "hysteresis", "x": x, "enter": enter, "clear": clear, "high": high, "enter_for": enter_for,
                "clear_for": clear_for, "on": on, "off": off, "up": ups, "down": downs})


# ---------------------------------------------------------------- groups of wells

GROUP_NOTE = "Each well counts once. Missing when any well in the group is missing, because a partial total would look like a drop."


def _members(ctx: Any, group: Val, tag: str, skip_self: bool = False) -> np.ndarray:
    type_code, _, field_id = tag.partition(".")
    if type_code not in ("MTR", "POC", "CMP") or not field_id:
        raise CalcError(f'"{tag}" is not a tag', None, 'Write it like "MTR.F4".', "Binding")
    wells = [w for w in group.data if not (skip_self and w == ctx.data.well)]
    devices = sorted({ctx.data.field.device_for(type_code, w) for w in wells})  # a shared compressor counts once
    if not devices:
        raise CalcError("The group has no other wells", None, "", "Binding")
    streams = [ctx.data.stream(d, field_id) for d in devices]
    if streams[0].kind != "num":
        raise CalcError(f"{tag} is not a number", None, "", "Type")
    return np.vstack([s.data for s in streams]), streams[0].unit


def grouped(name: str, func: Callable, description: str, share: float, note: str, skip_self: bool = False) -> None:
    def impl(ctx: Any, group: Val, tag: str) -> Val:
        block, unit = _members(ctx, group, tag, skip_self)
        enough = np.isfinite(block).mean(axis=0) >= share
        out = np.full(ctx.n, np.nan)
        if enough.any():
            out[enough] = func(block[:, enough], axis=0)
        return Val(out, "num", unit)
    fn(name, "group:group tag:text", "aggregating", description, f'{name}(group("compressor"), "MTR.F4")', note)(impl)


PART_NOTE = "Each well counts once. Needs at least 75% of the group to have a reading."
grouped("group_sum", np.nansum, "Total of one tag over a group of wells.", 1.0, GROUP_NOTE)
grouped("group_avg", np.nanmean, "Average of one tag over a group of wells.", 0.75, PART_NOTE)
grouped("group_median", np.nanmedian, "Middle value of one tag over a group of wells.", 0.75, PART_NOTE)
grouped("group_median_excluding_self", np.nanmedian, "Middle value of one tag over the other wells in the group.", 0.75, PART_NOTE, True)

# ---------------------------------------------------------------- handled by the engine itself, documented here

for name, params, behavior, description, example, caution, returns in [
    ("tag", "device:any field:text", "source", "A measurement from one device, by tag ID or title.", 'tag("20001", "Tubing Pressure")',
     "Stays on that device when you switch wells. Names such as TP and CP follow the selected well.", "the tag's unit"),
    ("calc", "name:text output:text", "source", "An output from another saved calculation.", 'calc("Pressure watch", "DP")',
     "Uses the latest saved revision, on the same well.", "that output's unit"),
    ("group", "*wells:anys", "source", 'A group of wells: "compressor" for every well on the same compressor, "all", or well numbers.',
     'group("compressor")', "", "group"),
    ("parameter", "label:text default:number unit:text=None min:number=None max:number=None", "setting",
     "A number you can change from the page without editing code.", 'parameter("Warning enter", 25, unit="psi")', "", "the given unit"),
    ("output", "name:text value:any unit:text=None type:text=None", "result", "Publishes a result so it can be charted, exported and reused.",
     'output("DP", DP, unit="psi")', "unit only labels the result. It does not convert it.", ""),
    ("state", "name:text rules:any min_dwell:span?=None", "stateful",
     "Picks the first rule that is true, from top to bottom. Put the most serious state first.",
     'state(name="Pump", rules=[("LOW_FILL", FILL < 70), ("NORMAL", True)])',
     "If a rule above the first true one is unknown, the state is UNKNOWN, so a serious condition is never hidden. min_dwell holds a state for a minimum time unless a higher rule becomes true.", "state"),
    ("state_style", "state:any name:text color:text=None severity:number=None", "display", "Sets a state's color and severity.",
     'state_style(PUMP, "LOW_FILL", color="#F97316", severity=2)', "", ""),
    ("overlay_state", "state:any style:text=None show_transitions:any=None show_thresholds:any=None", "display",
     "Draws a state on the chart.", 'overlay_state(PUMP, style="background_and_ribbon", show_thresholds=True)',
     'style is "background", "ribbon" or "background_and_ribbon".', ""),
    ("alarm", "name:text when:cond message:text=None severity:number=None enter_for:span?=None clear_for:span?=None acknowledge:any=None", "event",
     "Records an event each time a condition becomes true.", 'alarm(name="Low fillage", when=FILL < 70, message="Check the pump", enter_for="1h")',
     "A missing reading never closes an alarm. Alarms here only inform; they cannot control equipment.", "")]:
    fn(name, params, behavior, description, example, caution, returns)(None)

"""Beta momentum tools on the 15-minute grid. Time windows count slots and step windows count readings."""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

import numpy as np
import pandas as pd

from calc import beta
from calc.functions import finite, fn, longest
from calc.values import CalcError, STEP, Val

# Each numeric tag exactly once, including the compressor serving the selected well.
WELL_TAGS = ("MDP", "MP", "MT", "Q", "VY", "VB", "SPM", "RUN", "PEAK", "MINLOAD", "FILL",
             "AMPS", "TP", "CP", "SUC", "DIS", "DT", "RPM", "OILP", "OT", "CT", "VIB")
HISTORY = "A missing reading pauses the calculation. More than 4 hours missing starts a fresh run."


def _runs(x):
    seen = np.flatnonzero(np.isfinite(x))
    if len(seen):
        yield from np.split(seen, np.flatnonzero(np.diff(seen) > 17) + 1)


def _unit(x, length=40):
    scale = beta.normal_step(x, length)
    return np.where(scale > 1e-12, scale, np.nan)


def _spread_gap(delta, speed):
    def scaled(values):
        series = pd.Series(values)
        spread = series.shift().rolling(672, min_periods=336).std()
        return series / spread.where(spread > 1e-12)
    return (scaled(delta) - scaled(speed)).to_numpy()


@fn("speed_gap", "delta:num speed:num", "rolling",
    "Subtract speed from delta after dividing each by its own prior seven-day spread.",
    "speed_gap(rolling_delta(TP), kalman_speed(TP))",
    "Needs at least half the week for both series. A small spread can magnify noise.", "scaled difference")
def _gap(ctx, delta, speed):
    return Val(_spread_gap(finite(delta.full(ctx.n)), finite(speed.full(ctx.n))),
               lookback=longest(delta, speed) + 672 * STEP)


@dataclass
class Move:
    """Grid positions of a detected move and the first time it recovered halfway."""
    start: int
    trigger: int
    extreme: int
    half: int | None = None
    bars: int | None = None


def _recovery(x, scale):
    """Start at the largest excursion from the preceding six readings. Track the extreme until half back."""
    share, time, extra, hits = np.full((4, len(x)), np.nan)
    events = []
    for indices in _runs(x):
        points, prices, units = indices.tolist(), x[indices].tolist(), scale[indices].tolist()
        if len(indices) < 7:
            continue
        # The earliest largest excursion from each preceding six observations.
        seen = x[indices]
        prior = np.lib.stride_tricks.sliding_window_view(seen[:-1], 6)
        starts = np.abs(seen[6:, None] - prior).argmax(axis=1).tolist()
        event, ready = None, 6
        for k, i in enumerate(points):
            value = prices[k]
            # Give an unfinished event one day of readings. Suppress overlapping triggers.
            if event is not None and k - began >= 96:
                event = None
            if event is None:
                if k < ready or not units[k] > 0:
                    continue
                start = k - 6 + starts[k - 6]
                base = prices[start]
                move = value - base
                if abs(move) < 4 * units[k]:
                    continue
                event = Move(points[start], i, i)
                events.append(event)
                began = peak = k
            if event.half is None and (value - prices[peak]) * move > 0:
                peak, event.extreme = k, i
            share[i] = (prices[peak] - value) / (prices[peak] - base)
            extra[i] = max(0.0, (value - base) / move - 1)
            if event.half is None and share[i] >= 0.5:
                event.half, event.bars = i, k - peak
                hits[i] = event.bars
            if event.half is not None:
                time[i] = event.bars
            if share[i] >= 1:
                event, ready = None, k + 6
    # Each completion votes once. Both windows must have elapsed before comparing.
    medians = pd.Series(hits).rolling(192, min_periods=1).median()
    drift = (medians / medians.shift(192)).to_numpy(copy=True)  # pandas 3 hands back a read-only view
    drift[:383] = np.nan
    drift[~np.isfinite(x)] = np.nan
    return (share, time, extra, drift), events


def snapshots(x):
    """Return recovery share, readings to half, further movement and drift."""
    x = finite(np.asarray(x, dtype=float))
    return _recovery(x, _unit(x))[0]


def moves(x):
    """Return distinct move records, including those with no known half-recovery."""
    x = finite(np.asarray(x, dtype=float))
    return _recovery(x, _unit(x))[1]


@fn("snap_back", "x:num metric:text=share", "stateful",
    "Follow a four-size move within six readings. Choose share, time, extension or drift.",
    'snap_back(TP, "time")', "A new move can be hidden while an earlier one is still open. " + HISTORY, "share or readings")
def _snap(ctx, x, metric):
    keys = ("share", "time", "extension", "drift")
    if metric not in keys:
        raise CalcError("Choose share, time, extension or drift.")
    data = snapshots(x.full(ctx.n))[keys.index(metric)]
    return Val(data, lookback=x.lookback + 480 * STEP)


def _macd(x, scale):
    out = np.full(len(x), np.nan)
    for at in _runs(x):
        s = pd.Series(x[at])
        line = s.ewm(span=12, adjust=False).mean() - s.ewm(span=26, adjust=False).mean()
        histogram = line - line.ewm(span=9, adjust=False).mean()
        out[at] = histogram.to_numpy() / scale[at]
    return out


@fn("macd_histogram", "x:num", "stateful", "Distance of the 12 and 26 reading MACD line from its 9 reading average, in normal steps.",
    "macd_histogram(TP)", HISTORY, "normal steps")
def _histogram(ctx, x):
    data = finite(x.full(ctx.n))
    return Val(_macd(data, _unit(data)), lookback=x.lookback + 200 * STEP)


def _cusums(moves):
    down, up = np.full((2, len(moves)), np.nan)
    for at in _runs(moves):
        loss = gain = 0.0
        for i, value in zip(at.tolist(), moves[at].tolist()):
            loss = max(0.0, loss - value - 0.5)
            gain = max(0.0, gain + value - 0.5)
            down[i], up[i] = loss, gain
            if loss >= 5:
                loss = 0.0
            if gain >= 5:
                gain = 0.0
    return down, up


@fn("cusum", "moves:num side:text=down", "stateful", "Add signed steps beyond half a size and restart after reaching five.",
    'cusum(move_size(TP), "down")', HISTORY, "normal steps")
def _sum(ctx, moves, side):
    if side not in ("down", "up"):
        raise CalcError("Choose down or up.")
    return Val(_cusums(finite(moves.full(ctx.n)))[int(side == "up")], lookback=moves.lookback)


def _windows(x, scale, wanted):
    """Fixed windows on actual observations. Keep the original times for the slope."""
    output = {key: np.full(len(x), np.nan) for key in wanted}
    for at in _runs(x):
        s = pd.Series(x[at])
        if "position" in wanted:
            window = s.rolling(14)
            low, high = window.min(), window.max()
            output["position"][at] = 100 * (s - low) / (high - low).where(high > low)
        if "efficiency" in wanted:
            travel = s.diff().abs().rolling(14).sum()
            output["efficiency"][at] = s.diff(14).abs() / travel.where(travel > 0)
        if "bollinger" in wanted:
            window = s.rolling(20)
            spread = window.std()
            output["bollinger"][at] = (s - window.mean()) / (2 * spread.where((spread > 1e-12) & (window.max() > window.min())))
        if len(at) >= 12 and ("slope" in wanted or "trend" in wanted):
            # Twelve readings give 66 pairs. Batches bound memory on long histories.
            a, b = np.triu_indices(12, 1)
            times = np.lib.stride_tricks.sliding_window_view(at, 12)
            readings = np.lib.stride_tricks.sliding_window_view(x[at], 12)
            regular = at[-1] - at[0] + 1 == len(at)
            for j in range(0, len(times), 1024):
                batch = readings[j:j + 1024]
                slots = times[j:j + 1024]
                last = slots[:, -1]
                diff = batch[:, b] - batch[:, a]
                if "trend" in wanted:
                    output["trend"][last] = np.sign(diff).sum(axis=1)
                if "slope" in wanted:
                    # A regular grid uses the same pair distances in all windows.
                    diff /= (b - a) if regular else (slots[:, b] - slots[:, a])
                    slope = np.median(diff, axis=1, overwrite_input=True)
                    output["slope"][last] = 4 * slope / scale[last]
    return output


@fn("trend_window", "x:num metric:text=trend", "rolling",
    "Choose position over 14 readings, efficiency over 14 changes, slope or trend over 12 readings, or Bollinger over 20.",
    'trend_window(TP, "slope")', HISTORY, "depends on the chosen measure")
def _window(ctx, x, metric):
    if metric not in ("position", "efficiency", "slope", "trend", "bollinger"):
        raise CalcError("Choose position, efficiency, slope, trend or bollinger.")
    data = finite(x.full(ctx.n))
    sizes = _unit(data) if metric == "slope" else None
    return Val(_windows(data, sizes, [metric])[metric], lookback=x.lookback + (200 if sizes is not None else 20) * STEP)


def _extreme(x):
    s = pd.Series(x)
    prior = s.shift().rolling(96, min_periods=72)
    low, high = prior.min(), prior.max()
    out = ((s < low) | (s > high)).where(s.notna() & low.notna()).to_numpy(dtype=float, copy=True)
    out[:96] = np.nan
    return out


@fn("new_extreme", "x:num", "rolling", "True on a strict break of the previous 24-hour range.",
    "new_extreme(TP)", "Requires 72 of the previous 96 readings. A tie does not count.", "true or false")
def _edge(ctx, x):
    return Val(_extreme(finite(x.full(ctx.n))), "bool", lookback=x.lookback + 96 * STEP)


@fn("noise_change", "x:num", "stateful", "Normal step over ten hours divided by the one over seven days.",
    "noise_change(TP)", HISTORY, "ratio")
def _noise(ctx, x):
    data = finite(x.full(ctx.n))
    return Val(_unit(data) / _unit(data, 672), lookback=x.lookback + 672 * STEP)


def _indicator(name, x):
    ctx = SimpleNamespace(n=len(x))
    if name == "delta":
        return beta._delta(ctx, Val(x), 6, 21, 4, "4h").data
    if name == "speed":
        return beta._speed(ctx, Val(x), "10h", 0.05, "4h").data
    if name == "size":
        return beta._size(ctx, Val(x), "10h").data
    band = beta._band(ctx, Val(x), 6, 21, 4, "4h")
    return beta._rarity(ctx, band, "30d", "both", 0.5).data


def _count(series):
    rare = np.asarray(list(series))
    return np.where(np.isfinite(rare).any(axis=0), (rare > 100).sum(axis=0), np.nan)


@fn("breadth", "*values:nums", "rolling", "Count streams with a band rarer than one in a hundred.",
    "breadth(TP, CP)", "Each stream is compared with itself. Missing or warming streams do not vote.", "streams")
def _breadth(ctx, *values):
    if any(v.scalar for v in values) or len(values) > len(WELL_TAGS):
        raise CalcError("Select up to 22 numeric streams.")
    if len({id(v.data) for v in values}) != len(values):
        raise CalcError("Select each stream only once.")
    series = (_indicator("rarity", finite(v.full(ctx.n))) for v in values)
    return Val(_count(series), lookback=longest(*values) + 3090 * STEP)


def compute_extra(streams, stream, base=None, well_rarity=None):
    """Calculate new Beta results for one aligned stream, reusing the seven starter results if supplied.

    For tubing pressure also pass the aligned casing and other well streams. The optional
    well_rarity maps those stream names to their precomputed band rarity arrays.
    """
    x = finite(np.asarray(streams[stream], dtype=float))
    base = {} if base is None else base
    delta = base["rolling_delta"] if "rolling_delta" in base else _indicator("delta", x)
    speed = base["kalman_speed"] if "kalman_speed" in base else _indicator("speed", x)
    step = base["move_size"] if "move_size" in base else _indicator("size", x)
    rare = base["band_rarity"] if "band_rarity" in base else _indicator("rarity", x)
    scale = _unit(x)
    share, time, extension, drift = _recovery(x, scale)[0]
    down, up = _cusums(step)
    windows = _windows(x, scale, ("position", "efficiency", "slope", "trend", "bollinger"))
    out = {"B12": _spread_gap(delta, speed), "B13": share, "B14": time, "B15": extension, "B16": drift,
           "B17": _macd(x, scale), "B19": windows["position"], "B20": windows["efficiency"],
           "B21": down, "B22": up, "B23": windows["slope"], "B24": windows["trend"],
           "B25": windows["bollinger"], "B26": _extreme(x), "B27": scale / _unit(x, 672), "B30": np.log10(rare)}
    from calc.beta_attention import compute_attention
    from calc.partials import compute_partials
    out |= compute_attention(x, base.get("rsi_slow"), base.get("is_frozen"))
    out |= compute_partials(x, finite(np.asarray(streams["CP"], dtype=float)) if stream == "TP" and "CP" in streams else None)
    if stream == "TP":
        if "CP" in streams:
            out["B28"] = delta - _indicator("delta", finite(np.asarray(streams["CP"], dtype=float)))
        counts = dict(well_rarity or {})
        counts["TP"] = rare
        for key in WELL_TAGS:
            if key in streams and key not in counts:
                counts[key] = _indicator("rarity", finite(np.asarray(streams[key], dtype=float)))
        out["B29"] = _count(counts[key] for key in WELL_TAGS if key in counts)
    return out

"""A second, deliberately simple evaluator for Default and Beta. It shares no code with calc/.

Every stream is a plain list with None for missing. Windows are slices, statistics come from the standard library,
and each rule is written from its description, not from the engine.
"""
import ast
import math
import re
import statistics as st

SLOT = 0.25  # hours


def size(text):
    number, unit = re.fullmatch(r"(\d+)(m|h|d|obs)", text).groups()
    return round(int(number) * {"m": 1 / 15, "h": 4, "d": 96, "obs": 1}[unit])


def windows(x, text, share=0.75, least=1):
    """The known readings of each trailing window, or None when too few are known."""
    w = size(text)
    for i in range(len(x)):
        got = [v for v in x[max(0, i - w + 1):i + 1] if v is not None]
        yield got if len(got) >= max(least, math.ceil(w * share - 1e-9)) else None


def roll(func, least=1):
    return lambda x, w: [None if g is None else func(g) for g in windows(x, w, least=least)]


def quantile(g, q):
    g, at = sorted(g), (len(g) - 1) * q
    return g[int(at)] + (g[min(int(at) + 1, len(g) - 1)] - g[int(at)]) * (at - int(at))


def mad(g):
    return st.median(abs(v - st.median(g)) for v in g)


def each(func):
    return lambda *xs: [None if any(v is None for v in vs) else func(*vs) for vs in zip(*xs)]


def before(x, w):
    k = size(w)
    return [None] * min(k, len(x)) + x[:max(0, len(x) - k)]


def pairs(x, y, w):
    both = [(a, b) if a is not None and b is not None else None for a, b in zip(x, y)]
    return windows(both, w, least=2)


def cov(g):
    a, b = [p[0] for p in g], [p[1] for p in g]
    ma, mb = st.fmean(a), st.fmean(b)
    return sum((p - ma) * (q - mb) for p, q in g) / (len(g) - 1)


def corr(g):
    a, b = st.stdev([p[0] for p in g]), st.stdev([p[1] for p in g])
    return None if a <= 1e-9 or b <= 1e-9 else cov(g) / a / b


def slope(x, w):
    out = []
    for g in windows([None if v is None else (i * SLOT, v) for i, v in enumerate(x)], w, least=2):
        if g is None:
            out.append(None)
            continue
        mt, mv = st.fmean(p[0] for p in g), st.fmean(p[1] for p in g)
        out.append(sum((t - mt) * (v - mv) for t, v in g) / sum((t - mt) ** 2 for t, _ in g))
    return out


def zscore(x, w):
    out = []
    for v, g in zip(x, windows(x, w, least=2)):
        flat = g is None or st.stdev(g) <= 1e-9 * max(1, abs(st.fmean(g)))
        out.append(None if v is None or flat else (v - st.fmean(g)) / st.stdev(g))
    return out


def areas(x):
    return [None] + [None if a is None or b is None else (a + b) / 2 * SLOT for a, b in zip(x, x[1:])]


def integrate(x, w, per):
    return [None if g is None else sum(g) / {"day": 24, "hour": 1, "minute": 1 / 60}[per] for g in windows(areas(x), w)]


def ema(x, w):
    out, value, last = [], None, None
    for i, v in enumerate(x):
        if v is None:
            out.append(None)
            continue
        if value is None:
            value = v
        else:
            keep = math.exp(-(i - last) / size(w))
            value = keep * value + (1 - keep) * v
        last = i
        out.append(value)
    return out


def age(x):
    return [next((900 * k for k in range(i + 1) if x[i - k] is not None), None) for i in range(len(x))]


def edge(old, new):
    return lambda c: [None] + [None if a is None or b is None else a == old and b == new for a, b in zip(c, c[1:])]


def streak(c):
    out = []
    for i, v in enumerate(c):
        k = 0
        while i - k >= 0 and c[i - k] is True:
            k += 1
        out.append(None if v is None else k)
    return out


def elapsed(c):
    return [next((k * SLOT for k in range(i + 1) if c[i - k] is True), None) for i in range(len(c))]


def hold(c, w, gaps="pause"):
    seen, out = [], []
    for v in c:
        if v is None:
            if gaps == "restart":
                seen.clear()
            out.append(None)
        else:
            seen.append(v)
            needed=size(w)+(not w.endswith("obs"))
            out.append(len(seen)>=needed and all(seen[-needed:]))
    return out


def hysteresis(x, enter, clear, direction="high", enter_for=None, clear_for=None, gaps="pause"):
    on, off = (size(w) + (not w.endswith("obs")) if w else 1 for w in (enter_for, clear_for))
    state, out, history = None, [], []
    for v,e,c in zip(x,enter,clear):
        if None in (v,e,c):
            if gaps == "restart":
                history.clear()
            out.append(None)
            continue
        high=direction=="high"
        history.append(1 if (v>=e if high else v<=e) else -1 if (v<=c if high else v>=c) else 0)
        if history[-on:]==[1]*on:
            state=True
        elif history[-off:]==[-1]*off:
            state=False
        out.append(state)
    return out


def held(c):  # share of known readings
    return st.fmean([1.0 if v else 0.0 for v in c])


def scalar(value):
    """Numeric literals in this evaluator normally arrive as constant lists."""
    return value[0] if isinstance(value, list) else value


def runs(x, restart="4h"):
    """Lists of reading positions. A short gap pauses, a longer one starts a new run."""
    limit, run = size(restart), []
    for i, v in enumerate(x):
        if v is None:
            continue
        if run and i - run[-1] - 1 > limit:
            yield run
            run = []
        run.append(i)
    if run:
        yield run


def wilder(x, bars, restart, score):
    """Score the smoothed gains and losses after averaging the first n steps."""
    n, result = int(scalar(bars)), [None] * len(x)
    for run in runs(x, restart):
        if len(run) <= n:
            continue
        moves = [x[j] - x[i] for i, j in zip(run, run[1:])]
        gain = st.fmean(max(d, 0) for d in moves[:n])
        loss = st.fmean(max(-d, 0) for d in moves[:n])
        for k in range(n, len(run)):
            if k > n:
                change = moves[k - 1]
                gain = ((n - 1) * gain + max(change, 0)) / n
                loss = ((n - 1) * loss + max(-change, 0)) / n
            if gain + loss > 1e-12:
                result[run[k]] = score(gain, loss)
    return result


def rsi(x, bars=14, restart="4h"):
    return wilder(x, bars, restart, lambda up, down: 100 * up / (up + down))


def smoothed_difference(x, fast, slow, smooth, restart, indicator):
    quick, anchor = indicator(x, fast, restart), indicator(x, slow, restart)
    count, out = int(scalar(smooth)), [None] * len(x)
    for run in runs(x, restart):
        differences = []
        for i in run:
            if quick[i] is not None and anchor[i] is not None:
                differences.append(quick[i] - anchor[i])
                if len(differences) >= count:
                    out[i] = st.fmean(differences[-count:])
    return out


def rolling_delta(x, fast=6, slow=21, smooth=4, restart="4h"):
    return smoothed_difference(x, fast, slow, smooth, restart, rsi)


def resistance_band(x, fast=6, slow=21, smooth=4, restart="4h"):
    def pull(up, down):
        # Bound the log odds at either extreme and near zero movement.
        floor = max(1e-12, (up + down) / 1000)
        return 0.5 * math.log(max(floor, up) / max(floor, down))
    def band(x, bars, restart):
        return wilder(x, bars, restart, pull)
    return smoothed_difference(x, fast, slow, smooth, restart, band)


def prior_sizes(x, run, window):
    """Root mean square of earlier steps, giving older steps less weight."""
    length = size(window)
    keep = (length - 1) / (length + 1)
    weighted_sum = weight = 0.0
    for k, (previous, current) in enumerate(zip(run, run[1:])):
        if k >= length and weighted_sum > 1e-24 * weight:
            yield previous, current, math.sqrt(weighted_sum / weight)
        weighted_sum = keep * weighted_sum + (x[current] - x[previous]) ** 2
        weight = keep * weight + 1


def move_size(x, window="10h"):
    result = [None] * len(x)
    for run in runs(x):
        for previous, current, normal in prior_sizes(x, run, window):
            result[current] = (x[current] - x[previous]) / normal
    return result


def kalman_speed(x, window="10h", agility=0.05, restart="4h"):
    """Predict level, speed and acceleration. Correct them using the observed level."""
    def dot(a, b):
        return sum(i * j for i, j in zip(a, b))

    transition = [[1, 1, 0.5], [0, 0.94, 1], [0, 0, 0.85]]
    process = [a * scalar(agility) for a in (1, 1.5, 0.5)]
    out = [None] * len(x)
    for run in runs(x, restart):
        state = None
        covariance = [[2.5, 0, 0], [0, 2.5, 0], [0, 0, 2.5]]
        for previous, current, normal in prior_sizes(x, run, window):
            if state is None:
                state = [x[previous], 0, 0]
            prediction = [dot(row, state) for row in transition]
            # Forecast covariance F P F' plus process noise. Only level is observed.
            fp = [[dot(row, col) for col in zip(*covariance)] for row in transition]
            forecast = [[dot(row, col) for col in transition] for row in fp]
            for j, noise in enumerate(process):
                forecast[j][j] += noise
            gain = [row[0] / (1 + forecast[0][0]) for row in forecast]
            error = x[current] - prediction[0]
            state = [v + g * error for v, g in zip(prediction, gain)]
            covariance = [[v - g * a for v, a in zip(row, forecast[0])]
                          for row, g in zip(forecast, gain)]
            out[current] = state[1] / normal
    return out


def rarity(x, window="30d", side="both", min_coverage=0.5):
    """Count ties in full. A two-sided result allows either tail to be extreme."""
    out = []
    for v, sample in zip(x, windows(x, window, share=scalar(min_coverage), least=20)):
        if sample is None or v is None:
            out.append(None)
            continue
        low = sum(a <= v for a in sample)
        high = sum(a >= v for a in sample)
        count = {"low": low, "high": high, "both": min(len(sample), 2 * min(low, high))}[side]
        out.append(len(sample) / count)
    return out


def is_frozen(x, window="3h"):
    count = size(window) + (not window.endswith("obs"))
    result = []
    for i in range(len(x)):
        sample = x[max(0, i + 1 - count):i + 1]
        result.append(None if len(sample) < count or None in sample else min(sample) == max(sample))
    return result


FUNCTIONS = {
    "rsi": rsi, "rolling_delta": rolling_delta, "resistance_band": resistance_band,
    "move_size": move_size, "kalman_speed": kalman_speed, "rarity": rarity, "is_frozen": is_frozen,
    "abs": each(abs), "max": each(max), "min": each(min), "trunc": lambda x, d=None: each(lambda v: math.trunc(v * 10 ** (d or [0])[0]) / 10 ** (d or [0])[0])(x),
    "round": lambda x, d: each(lambda v: round(v, int(d[0])))(x), "clip": each(lambda v, a, b: min(max(v, a), b)),
    "safe_div": each(lambda a, b: None if b == 0 else a / b), "between": each(lambda v, a, b: a <= v <= b),
    "delta": lambda x, w: each(lambda a, b: a - b)(x, before(x, w)), "abs_delta": lambda x, w: each(lambda a, b: abs(a - b))(x, before(x, w)),
    "pct_change": lambda x, w: each(lambda a, b: None if b == 0 else 100 * (a - b) / abs(b))(x, before(x, w)),
    "rate_of_change": lambda x, w: each(lambda a, b: (a - b) / (size(w) * SLOT))(x, before(x, w)),
    "rolling_avg": roll(st.fmean), "rolling_median": roll(st.median), "rolling_min": roll(min), "rolling_max": roll(max),
    "rolling_std": roll(st.stdev, 2), "rolling_var": roll(st.variance, 2), "rolling_range": roll(lambda g: max(g) - min(g)),
    "rolling_iqr": roll(lambda g: quantile(g, 0.75) - quantile(g, 0.25)), "rolling_mad": roll(mad), "rolling_rms": roll(lambda g: math.sqrt(st.fmean(v * v for v in g))),
    "rolling_percentile": lambda x, p, w: roll(lambda g: quantile(g, p[0] / 100))(x, w), "rolling_zscore": zscore, "rolling_slope": slope,
    "rolling_corr": lambda x, y, w: [None if g is None else corr(g) for g in pairs(x, y, w)], "rolling_cov": lambda x, y, w: [None if g is None else cov(g) for g in pairs(x, y, w)],
    "rolling_count": lambda x, w: [sum(v is not None for v in x[max(0, i - size(w) + 1):i + 1]) for i in range(len(x))],
    "coverage": lambda x, w: [sum(v is not None for v in x[max(0, i - size(w) + 1):i + 1]) / size(w) for i in range(len(x))],
    "integrate_rate": integrate, "time_weighted_avg": lambda x, w: [None if g is None else sum(g) / (len(g) * SLOT) for g in windows(areas(x), w)],
    "ema": ema, "age": age, "is_missing": lambda x: [v is None for v in x], "is_valid": lambda x: [v is not None for v in x], "is_finite": lambda x: [v is not None for v in x],
    "is_stale": lambda x, w: [a is None or a > size(w) * 900 for a in age(x)],
    "rising_edge": edge(False, True), "falling_edge": edge(True, False), "changed": lambda x: [None] + [None if a is None or b is None else a != b for a, b in zip(x, x[1:])],
    "duration": lambda c, w: [None if g is None else sum(g) * SLOT for g in windows(c, w)], "rolling_true_fraction": lambda c, w: [None if g is None else held(g) for g in windows(c, w)],
    "rolling_event_count": lambda c, w: [sum(v is True for v in c[max(0, i - size(w) + 1):i + 1]) for i in range(len(c))],
    "elapsed_since": elapsed, "consecutive_count": streak, "hold_for": hold, "hysteresis": hysteresis,
}


class Reference:
    """streams maps a short name such as TP to its list; members(name, tag, skip_self) gives one list per device in a group."""

    def __init__(self, streams, derived, members, n):
        self.streams, self.derived, self.members, self.n, self.seen = streams, derived, members, n, {}

    def run(self, code, params=None):
        self.params = params or {}
        code = re.sub(r"\bAND\b", "and", re.sub(r"\bOR\b", "or", re.sub(r"\bNOT\b", "not", code)))
        self.names, result = {}, None
        for line in ast.parse(code).body:
            if isinstance(line, ast.Assign):
                self.names[line.targets[0].id] = line.value
                result = line.targets[0].id
        return self.get(ast.Name(result))

    def get(self, node):
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, str) else [node.value] * self.n
        if isinstance(node, ast.Name):
            if node.id in self.names:
                return self.get(self.names[node.id])
            if node.id in self.streams:
                return self.streams[node.id]
            if node.id not in self.seen:
                self.seen[node.id] = self.get(ast.parse(self.derived[node.id], mode="eval").body)
            return self.seen[node.id]
        if isinstance(node, ast.UnaryOp):
            return each((lambda v: not v) if isinstance(node.op, ast.Not) else (lambda v: -v))(self.get(node.operand))
        if isinstance(node, ast.BinOp):
            return each({ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Pow: lambda a, b: a ** b,
                         ast.Div: lambda a, b: None if b == 0 else a / b}[type(node.op)])(self.get(node.left), self.get(node.right))
        if isinstance(node, ast.BoolOp):
            settles, rows = isinstance(node.op, ast.Or), zip(*(self.get(v) for v in node.values))
            return [settles if settles in r else None if None in r else not settles for r in rows]
        if isinstance(node, ast.Compare):
            sides = [self.get(node.left), self.get(node.comparators[0])]
            sides = [[s] * self.n if isinstance(s, str) else s for s in sides]
            return each({ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b, ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b,
                         ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b}[type(node.ops[0])])(*sides)
        name = node.func.id
        if name == "parameter":
            return [self.params.get(node.args[0].value, node.args[1].value)] * self.n
        if name.startswith("group_"):
            rows = list(zip(*self.members(node.args[1].value, name.endswith("excluding_self"))))
            func = {"group_sum": sum, "group_avg": st.fmean}.get(name, st.median)
            share = 1 if name == "group_sum" else 0.75
            return [func([v for v in r if v is not None]) if sum(v is not None for v in r) >= share * len(r) else None for r in rows]
        return FUNCTIONS[name](*(self.get(a) for a in node.args), **{k.arg: self.get(k.value) for k in node.keywords})

# Further Beta formulas. Only standard-library lists, directly calculated statistics
# and the independent Wilder, rarity and step calculations above are used here.
def speed_gap(delta, speed):
    def scaled(series):
        out = []
        for i, v in enumerate(series):
            prior = [a for a in series[max(0, i - 672):i] if a is not None]
            spread = st.stdev(prior) if v is not None and len(prior) >= 336 else 0
            out.append(v / spread if spread > 1e-12 else None)
        return out
    return each(lambda a, b: a - b)(scaled(delta), scaled(speed))


def snap_back(x, metric="share"):
    """Scan ahead one reading at a time from each trigger. Save the completion once."""
    answer, completion = [None] * len(x), [None] * len(x)
    for run in runs(x):
        scales = {j: step for _, j, step in prior_sizes(x, run, "10h")}
        cursor = 6
        while cursor < len(run):
            trigger = run[cursor]
            earlier = run[cursor - 6:cursor]
            origin = max(earlier, key=lambda j: abs(x[j] - x[trigger]))
            movement = x[trigger] - x[origin]
            if abs(movement) < 4 * scales.get(trigger, math.inf):
                cursor += 1
                continue
            half = None
            extreme = cursor
            for k in range(cursor, min(cursor + 96, len(run))):
                index = run[k]
                if half is None:
                    more = x[index] > x[run[extreme]] if movement > 0 else x[index] < x[run[extreme]]
                    if more:
                        extreme = k
                remaining = (x[index] - x[origin]) / (x[run[extreme]] - x[origin])
                if remaining <= 0.5 and half is None:
                    half = completion[index] = k - extreme
                if metric == "share":
                    answer[index] = 1 - remaining
                elif metric == "time":
                    answer[index] = half
                elif metric == "extension":
                    answer[index] = max(0, (x[index] - x[trigger]) / movement)
                if remaining <= 0:
                    cursor = k + 6
                    break
            else:
                cursor += 96
    if metric == "drift":
        for k in range(384, len(x) + 1):
            first = [v for v in completion[k - 384:k - 192] if v is not None]
            last = [v for v in completion[k - 192:k] if v is not None]
            if first and last and x[k - 1] is not None:
                answer[k - 1] = st.median(last) / st.median(first)
    return answer


def macd_histogram(x):
    out = [None] * len(x)
    for run in runs(x):
        normal = {i: step for _, i, step in prior_sizes(x, run, "10h")}
        quick = slow = x[run[0]]
        signal = 0.0
        for i in run:
            quick += 2 / 13 * (x[i] - quick)
            slow += 2 / 27 * (x[i] - slow)
            signal += 2 / 10 * (quick - slow - signal)
            if i in normal:
                out[i] = (quick - slow - signal) / normal[i]
    return out


def cusum(moves, side="down"):
    out = [None] * len(moves)
    for run in runs(moves):
        total = 0.0
        for i in run:
            if total >= 5:
                total = 0.0
            total = max(0.0, total + (moves[i] if side == "up" else -moves[i]) - 0.5)
            out[i] = total
    return out


def trend_window(x, metric="trend"):
    out = [None] * len(x)
    width = {"position": 14, "efficiency": 15, "slope": 12, "trend": 12, "bollinger": 20}[metric]
    for run in runs(x):
        norm = {i: step for _, i, step in prior_sizes(x, run, "10h")}
        for k in range(width, len(run) + 1):
            times = run[k - width:k]
            i, sample = times[-1], [x[j] for j in times]
            if metric == "position" and max(sample) > min(sample):
                out[i] = 100 * (x[i] - min(sample)) / (max(sample) - min(sample))
            elif metric == "efficiency":
                distance = sum(abs(b - a) for a, b in zip(sample, sample[1:]))
                out[i] = abs(x[i] - sample[0]) / distance if distance else None
            elif metric == "bollinger" and st.stdev(sample) > 1e-12:
                out[i] = (x[i] - st.fmean(sample)) / (2 * st.stdev(sample))
            elif metric == "trend":
                out[i] = sum((x[j] > x[h]) - (x[j] < x[h]) for h in times for j in times if j > h)
            elif metric == "slope" and i in norm:
                slopes = [(x[j] - x[h]) / ((j - h) * SLOT) for h in times for j in times if j > h]
                out[i] = st.median(slopes) / norm[i]
    return out


def new_extreme(x):
    out = [None] * len(x)
    for i in range(96, len(x)):
        past = [v for v in x[i - 96:i] if v is not None]
        if len(past) >= 72 and x[i] is not None:
            out[i] = x[i] < min(past) or x[i] > max(past)
    return out


def noise_change(x):
    out = [None] * len(x)
    for run in runs(x):
        short = {i: step for _, i, step in prior_sizes(x, run, "10h")}
        for _, i, large in prior_sizes(x, run, "7d"):
            if i in short:
                out[i] = short[i] / large
    return out


def breadth(*streams):
    ranks = [rarity(resistance_band(values)) for values in streams]
    return [None if all(v is None for v in row) else sum(v is not None and v > 100 for v in row)
            for row in zip(*ranks)]


FUNCTIONS.update({
    "speed_gap": speed_gap, "snap_back": snap_back, "macd_histogram": macd_histogram,
    "cusum": cusum, "trend_window": trend_window, "new_extreme": new_extreme,
    "noise_change": noise_change, "breadth": breadth, "log10": each(math.log10),
})


# The locked alarm, from sorted lists of earlier readings.
def earlier_points(y, i, steps, needed, shares):
    past = sorted(v for v in y[max(0, i - steps):i] if v is not None)
    return [quantile(past, q) for q in shares] if len(past) >= needed else None


def distance(x, window="7d"):
    steps, out = size(window), []
    for i, v in enumerate(x):
        past, hour = earlier_points(x, i, steps, max(20, math.ceil(steps / 2)), (0.16, 0.5, 0.84)), [a for a in x[max(0, i - 3):i + 1] if a is not None]
        wander = (past[2] - past[0]) / 2 if past else 0
        out.append(None if v is None or len(hour) < 3 or wander <= 1e-12 else (st.fmean(hour) - past[1]) / wander)
    return out


def beyond_usual(y, window="30d"):
    steps, out = size(window), []
    for i, v in enumerate(y):
        past = None if v is None else earlier_points(y, i, steps, max(20, math.ceil(steps / 4)), (0.05, 0.5, 0.95))
        side = (past[2] - past[1] if v >= past[1] else past[1] - past[0]) if past else 0
        out.append((v - past[1]) / side if side > 1e-12 else None)
    return out


FUNCTIONS |= {"distance": distance, "beyond_usual": beyond_usual}


# Pseudo-RSI and partial derivatives, straight from the definitions.
def pseudo_rsi(x, bars=14, part="level", restart="4h"):
    bars, answer = scalar(bars), [None] * len(x)
    for run in runs(x, restart):
        odds, pushes = 0.0, 0                      # distance from the middle, measured as the room used on each side
        place = 50.0
        for before_, j, step in prior_sizes(x, run, "10h"):
            move = (x[j] - x[before_]) / step
            keep = math.exp(-abs(move) / bars)
            place = 100 - (100 - place) * keep if move > 0 else place * keep
            pushes += 1
            if pushes >= bars:
                answer[j] = place if part == "level" else (100 - place) / bars
    return answer


def usable(window):
    return max(20, math.ceil(size(window) / 4))


def line(y, x, given, window, step, i):
    """Least squares on the hourly changes in the window ending at i. Gives both slopes and the share explained."""
    w, k, rows = size(window), size(step), []
    for j in range(max(k, i - w + 1), i + 1):
        ends = [s[j] for s in (y, x, given) if s is not None] + [s[j - k] for s in (y, x, given) if s is not None]
        if None not in ends:
            half = len(ends) // 2
            rows.append([a - b for a, b in zip(ends[:half], ends[half:])])
    if len(rows) < usable(window):
        return None
    mid = [st.fmean(c) for c in zip(*rows)]
    c = lambda a, b: st.fmean((r[a] - mid[a]) * (r[b] - mid[b]) for r in rows)
    if given is None:
        if c(1, 1) <= 1e-12:
            return None
        bx, bz = c(0, 1) / c(1, 1), 0
        part = bx * c(0, 1)
    else:
        size_ = c(1, 1) * c(2, 2) - c(1, 2) ** 2
        if size_ <= 0.05 * c(1, 1) * c(2, 2) or min(c(1, 1), c(2, 2)) <= 1e-12:
            return None
        bx, bz = (c(0, 1) * c(2, 2) - c(0, 2) * c(1, 2)) / size_, (c(0, 2) * c(1, 1) - c(0, 1) * c(1, 2)) / size_
        part = bx * c(0, 1) + bz * c(0, 2)
    return bx, bz, min(100, max(0, 100 * part / c(0, 0))) if c(0, 0) > 1e-12 else None


def fits(pick):
    def run(y, x, given=None, window="7d", step="1h"):
        gone = [None in (a, b) or (given is not None and given[i] is None) for i, (a, b) in enumerate(zip(y, x))]
        found = [None if gone[i] else line(y, x, given, window, step, i) for i in range(len(y))]
        return [None if f is None else f[pick] for f in found]
    return run


def leftover(y, x, given=None, window="7d", step="1h"):
    answer = [None] * len(y)
    streams = [s for s in (y, x, given) if s is not None]
    for i in range(1, len(y)):
        rows = [[s[j] for s in streams] for j in range(max(0, i - size(window)), i)]
        rows, now = [r for r in rows if None not in r], [s[i] for s in streams]
        fitted = None if None in now or len(rows) < usable(window) else line(y, x, given, window, step, i - 1)
        if fitted:
            away = [v - st.fmean(c) for v, c in zip(now, zip(*rows))]
            answer[i] = away[0] - fitted[0] * away[1] - (fitted[1] * away[2] if given is not None else 0)
    return answer


FUNCTIONS |= {"pseudo_rsi": pseudo_rsi, "partial": fits(0), "explained": fits(2), "leftover": leftover}

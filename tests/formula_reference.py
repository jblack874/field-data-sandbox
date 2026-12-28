"""A second, deliberately simple evaluator for the 200 formulas. It shares no code with calc/.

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


def hold(c, w):
    needed, out = size(w) + 1, []
    for v, k in zip(c, streak(c)):
        # Once on it stays on while the condition does, and one false reading ends it.
        out.append(None if v is None else (k >= needed or (v and bool(out) and any(o is True for o in out[-1:]))))
    return out


def hysteresis(x, enter, clear, direction="high", enter_for=None, clear_for=None):
    on, off = (size(w) + 1 if w else 1 for w in (enter_for, clear_for))
    past = (lambda v, lim: v >= lim) if direction == "high" else (lambda v, lim: v <= lim)
    back = (lambda v, lim: v <= lim) if direction == "high" else (lambda v, lim: v >= lim)
    state, out = None, []
    for i, v in enumerate(x):
        def run(test, lim, k):
            part = x[max(0, i - k + 1):i + 1]
            return len(part) == k and all(p is not None and test(p, lim) for p in part)
        if state is not True and run(past, enter[i], on):
            state = True
        elif state is not False and run(back, clear[i], off):
            state = False
        out.append(None if v is None else state)
    return out


def held(c):  # share of known readings
    return st.fmean([1.0 if v else 0.0 for v in c])


FUNCTIONS = {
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

    def run(self, code):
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
            return [node.args[1].value] * self.n
        if name.startswith("group_"):
            rows = list(zip(*self.members(node.args[1].value, name.endswith("excluding_self"))))
            func = {"group_sum": sum, "group_avg": st.fmean}.get(name, st.median)
            share = 1 if name == "group_sum" else 0.75
            return [func([v for v in r if v is not None]) if sum(v is not None for v in r) >= share * len(r) else None for r in rows]
        return FUNCTIONS[name](*(self.get(a) for a in node.args), **{k.arg: self.get(k.value) for k in node.keywords})

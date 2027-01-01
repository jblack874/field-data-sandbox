"""Reads and runs the calculation language.

The user's text is parsed into a syntax tree and this file walks the tree itself, one allowed node type at a
time. Nothing is ever passed to eval, exec or compile-and-run, and there is no way to reach attributes,
imports, files or the network from a calculation.
"""
from __future__ import annotations

import ast
import difflib
import hashlib
import io
import math
import re
import time
import tokenize
from typing import Any, Callable

import numpy as np

from calc.data import DERIVED, Field, WellData
from calc.functions import REGISTRY, REQUIRED, Fn, difference_unit, longest
import calc.beta  # noqa: F401  adds the beta functions to the registry
from calc.values import STEP, CalcError, Span, Val, show

LIMITS = {"characters": 20_000, "nodes": 4_000, "depth": 60, "steps": 6_000, "seconds": 20, "outputs": 60, "chained": 12}
WORDS = {"AND": "and", "OR": "or", "NOT": "not"}
STATE_COLORS = {"NORMAL": "#22C55E", "WATCH": "#EAB308", "WARNING": "#F97316", "CRITICAL": "#EF4444", "DOWN": "#64748B",
                "RECOVERING": "#3B82F6", "UNKNOWN": "#94A3B8"}
SPARE_COLORS = ["#8B5CF6", "#06B6D4", "#EC4899", "#84CC16", "#F59E0B", "#14B8A6"]
COMPARE = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}
ALLOWED = (ast.Module, ast.Assign, ast.Expr, ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.BinOp, ast.UnaryOp, ast.BoolOp,
           ast.Compare, ast.Call, ast.keyword, ast.Name, ast.Constant, ast.List, ast.Tuple, ast.Load, ast.Store, ast.IfExp,
           ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.Pow, ast.USub, ast.UAdd, ast.And, ast.Or, ast.Not, *COMPARE)
NOT_ALLOWED = {ast.Import: "Imports are", ast.ImportFrom: "Imports are", ast.Attribute: "The dot in a name is", ast.Subscript: "Square-bracket lookups are",
               ast.For: "Loops are", ast.While: "Loops are", ast.Lambda: "Lambda is", ast.ListComp: "Loops are", ast.ClassDef: "Classes are",
               ast.If: "if blocks are", ast.JoinedStr: "f-strings are", ast.AugAssign: "Shortcuts like += are"}


def parse(source: str) -> ast.Module:
    """Parse and check every node against the allowed list."""
    if len(source) > LIMITS["characters"]:
        raise CalcError(f"The code is longer than {LIMITS['characters']:,} characters", None, "", "Limit")
    lines = source.splitlines(keepends=True)
    try:
        # AND, OR and NOT become Python's lowercase words. Same length, so error positions stay right.
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.NAME and tok.string in WORDS:
                row, col = tok.start
                line = lines[row - 1]
                lines[row - 1] = line[:col] + WORDS[tok.string] + line[col + len(tok.string):]
        tree = ast.parse("".join(lines))
    except (SyntaxError, tokenize.TokenError, IndentationError) as exc:
        error = CalcError(f"This line could not be read: {exc.args[0]}", None, "Check for a missing bracket, comma or quote.", "Syntax")
        error.line = getattr(exc, "lineno", None) or (exc.args[1][0] if len(exc.args) > 1 and isinstance(exc.args[1], tuple) else None)
        error.column = getattr(exc, "offset", None)
        raise error from None
    except (ValueError, RecursionError, MemoryError):
        raise CalcError("The code is nested too deeply or holds characters that cannot be read", None, "", "Limit") from None
    count, stack = 0, [(tree, 0)]
    while stack:
        node, depth = stack.pop()
        count += 1
        if count > LIMITS["nodes"] or depth > LIMITS["depth"]:
            raise CalcError("The code is too long or nested too deeply", node if hasattr(node, "lineno") else None, "Split it into steps.", "Limit")
        if not isinstance(node, ALLOWED):
            what = NOT_ALLOWED.get(type(node), f"{type(node).__name__} is")
            hint = "Use IF(condition, then, otherwise)." if isinstance(node, ast.If) else ""
            raise CalcError(f"{what} not part of the calculation language", node if hasattr(node, "lineno") else None, hint, "Syntax")
        stack.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
    return tree


def references(source: str) -> list[str]:
    """Names of other saved calculations this code uses."""
    try:
        tree = parse(source)
    except CalcError:
        return []
    return sorted({n.args[0].value for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                   and n.func.id == "calc" and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)})


class Shared:
    """Limits and saved-calculation results shared by a calculation and everything it uses."""

    def __init__(self, load_saved: Callable[[str], tuple[str, dict[str, float]] | None] | None):
        self.load_saved = load_saved or (lambda name: None)
        self.results: dict[str, "Runner"] = {}
        self.stack: list[str] = []
        self.made: dict[str, dict[str, Any]] | None = None  # calculated streams by name, read once per run
        self.making: list[str] = []
        self.steps, self.deadline = 0, time.monotonic() + LIMITS["seconds"]


class Runner:
    def __init__(self, source: str, data: WellData, params: dict[str, float] | None = None, name: str = "draft",
                 shared: Shared | None = None, load_saved: Callable[[str], tuple[str, dict[str, float]] | None] | None = None):
        self.source, self.data, self.name = source, data, name
        self.n, self.times = data.n, data.times
        self.overrides = params or {}
        self.shared = shared or Shared(load_saved)
        self.lines = source.splitlines()
        self.env: dict[str, Val] = {}
        self.functions: dict[str, ast.FunctionDef] = {}
        self.calls: list[str] = []
        self.outputs: dict[str, Val] = {}
        self.parameters: dict[str, dict[str, Any]] = {}
        self.styles: dict[int, dict[str, dict]] = {}
        self.overlays: list[dict[str, Any]] = []
        self.alarms: list[dict[str, Any]] = []
        self.warnings: list[dict[str, Any]] = []
        self.states: list[Val] = []

    # ------------------------------------------------------------ running

    def run(self) -> "Runner":
        for node in parse(self.source).body:
            self.statement(node, self.env)
        if not self.outputs:
            self.warn("Nothing is published yet", None, 'Add a line such as output("DP", DP, unit="psi").')
        return self

    def warn(self, message: str, node: Any, hint: str = "") -> None:
        entry = CalcError(message, node, hint, "Warning").as_dict()
        if entry not in self.warnings:
            self.warnings.append(entry)

    def statement(self, node: ast.stmt, env: dict[str, Val]) -> None:
        if isinstance(node, ast.FunctionDef):
            if env is not self.env:
                raise CalcError("A function cannot be defined inside another function", node, "", "Syntax")
            args = node.args
            if args.vararg or args.kwarg or args.kwonlyargs or args.posonlyargs or node.decorator_list:
                raise CalcError("Functions can only have plain inputs", node, "", "Syntax")
            if node.name in REGISTRY:
                raise CalcError(f"{node.name} is already a built-in function", node, "Pick another name.", "Name")
            if not isinstance(node.body[-1], ast.Return):
                raise CalcError(f"{node.name} must end with return", node, "", "Syntax")
            self.functions[node.name] = node
        elif isinstance(node, ast.Assign):
            if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                raise CalcError("Give each result one plain name", node, "Write it like DP = TP - CP.", "Syntax")
            name = node.targets[0].id
            if name in REGISTRY or name in self.functions:
                raise CalcError(f"{name} is a function, so it cannot be a variable", node, "Pick another name.", "Name")
            val = self.value(node.value, env)
            named = Val(val.data, val.kind, val.unit, name, val.lookback, val.trace, val.extra)
            if val.kind == "state":
                self.states[self.states.index(val)] = named
                self.styles[id(named)] = self.styles.pop(id(val), {})
            env[name] = named
        elif isinstance(node, ast.Expr):
            if not (isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):  # a docstring
                self.value(node.value, env)
        elif isinstance(node, ast.Return):
            raise CalcError("return belongs at the end of a function", node, "", "Syntax")

    def value(self, node: ast.AST, env: dict[str, Val]) -> Val:
        self.shared.steps += 1
        if self.shared.steps > LIMITS["steps"] or time.monotonic() > self.shared.deadline:
            raise CalcError("The calculation does too much work", node, "Use fewer steps or fewer nested functions.", "Limit")
        try:
            return self.dispatch(node, env)
        except CalcError as error:
            if error.line is None and hasattr(node, "lineno"):
                error.line, error.column = node.lineno, node.col_offset + 1
            raise
        except (ArithmeticError, ValueError, TypeError, MemoryError) as exc:
            raise CalcError(f"This step could not be calculated ({type(exc).__name__})", node) from exc

    def dispatch(self, node: ast.AST, env: dict[str, Val]) -> Val:
        if isinstance(node, ast.Constant):
            v = node.value
            if isinstance(v, bool):
                return Val(float(v), "bool")
            if isinstance(v, (int, float)):
                try:
                    return Val(float(v))
                except OverflowError:
                    raise CalcError("That number is too large", node, "", "Limit") from None
            if isinstance(v, str):
                return Val(v, "text")
            raise CalcError(f"{v!r} cannot be used here", node, "", "Syntax")
        if isinstance(node, ast.Name):
            return self.lookup(node, env)
        if isinstance(node, ast.BinOp):
            return self.arithmetic(node, self.value(node.left, env), self.value(node.right, env))
        if isinstance(node, ast.UnaryOp):
            x = self.value(node.operand, env)
            if isinstance(node.op, ast.Not):
                self.expect(x, "bool", node, "NOT")
                return Val(1 - x.data, "bool", None, None, x.lookback, {"kind": "not", "parts": [x]})
            self.expect(x, "num", node, "A minus or plus sign")
            return Val(-x.data if isinstance(node.op, ast.USub) else x.data, "num", x.unit, None, x.lookback)
        if isinstance(node, ast.BoolOp):
            parts = [self.value(v, env) for v in node.values]
            both = isinstance(node.op, ast.And)
            for p, v in zip(parts, node.values):
                self.expect(p, "bool", v, "AND" if both else "OR")
            stack = np.vstack([p.full(self.n) for p in parts])
            # False AND unknown is false; true OR unknown is true; otherwise unknown stays unknown.
            settles = (stack == (0 if both else 1)).any(axis=0)
            out = np.where(settles, 0.0 if both else 1.0, np.where(np.isnan(stack).any(axis=0), np.nan, 1.0 if both else 0.0))
            return Val(out, "bool", None, None, longest(*parts), {"kind": "and" if both else "or", "parts": parts})
        if isinstance(node, ast.Compare):
            if len(node.ops) != 1:
                raise CalcError("Compare two things at a time", node, "Write A <= X AND X <= B, or between(X, A, B).", "Syntax")
            return self.compare(node, self.value(node.left, env), COMPARE[type(node.ops[0])], self.value(node.comparators[0], env))
        if isinstance(node, ast.IfExp):
            call = ast.Call(ast.Name("IF"), [node.test, node.body, node.orelse], [])
            return self.call(ast.copy_location(call, node), env)
        if isinstance(node, ast.Call):
            return self.call(node, env)
        raise CalcError("Lists can only be used for state rules", node, "", "Syntax")

    def expect(self, val: Val, kind: str, node: Any, what: str) -> None:
        if val.kind != kind:
            words = {"num": "numbers", "bool": "true/false values", "cat": "text values", "state": "a state", "text": "text", "group": "a group"}
            raise CalcError(f"{what} needs {words[kind]}, but this is {words[val.kind]}", node,
                            "Compare it first, for example X > 5." if kind == "bool" and val.kind == "num" else "", "Type")

    def lookup(self, node: ast.Name, env: dict[str, Val]) -> Val:
        name = node.id
        if name in env:
            return env[name]
        if name in self.env and self.env[name].scalar:
            return self.env[name]  # constants and parameters are visible inside functions
        found = self.data.alias(name, node)
        if found is None and name in DERIVED:
            inner = ast.parse(DERIVED[name], mode="eval").body
            for part in ast.walk(inner):
                if hasattr(part, "lineno"):
                    part.lineno, part.col_offset = node.lineno, node.col_offset
            val = self.value(inner, {})
            found = Val(val.data, val.kind, val.unit, name, val.lookback, val.trace, val.extra)
        if found is None:
            found = self.calculated(name, node)
        if found is None:
            if name in REGISTRY:
                raise CalcError(f"{name} is a function, so it needs brackets", node, REGISTRY[name].example, "Name")
            close = difflib.get_close_matches(name, [*env, *self.env, *self.data.field.names, *DERIVED, *(self.shared.made or {}), *REGISTRY], 1, 0.6)
            raise CalcError(f"{name} is not defined", node, f"Did you mean {close[0]}?" if close else "Define it on an earlier line.", "Name")
        env[name] = found
        return found

    def calculated(self, name: str, node: Any) -> Val | None:
        """A calculated stream: the first output of its saved code, run on this well's data."""
        shared = self.shared
        if shared.made is None:
            shared.made = getattr(self.data.field, "made", dict)()
        if name not in shared.made:
            return None
        if name in shared.making:
            raise CalcError("Circular reference: " + " → ".join([*shared.making, name]), node, "A stream cannot use its own result.", "Dependency")
        key = f"stream {name}"
        if key not in shared.results:
            if len(shared.making) >= LIMITS["chained"]:
                raise CalcError("Too many calculated streams chained together", node, "", "Limit")
            shared.making.append(name)
            try:
                saved = shared.made[name]
                shared.results[key] = Runner(saved["source"], self.data, saved["params"], key, shared).run()
            except CalcError as error:
                if error.category == "Dependency":
                    raise
                raise CalcError(f"The stream {name} has an error: {error.message}", node, error.hint, "Dependency") from None
            finally:
                shared.making.pop()
        val = next(iter(shared.results[key].outputs.values()))
        return Val(val.data, val.kind, val.unit, name, val.lookback, val.trace, val.extra)

    # ------------------------------------------------------------ operators

    def arithmetic(self, node: ast.BinOp, a: Val, b: Val) -> Val:
        for side, part in ((a, node.left), (b, node.right)):
            self.expect(side, "num", part, "Arithmetic")
        x, y = a.data, b.data
        with np.errstate(all="ignore"):
            if isinstance(node.op, ast.Add):
                out = x + y
            elif isinstance(node.op, ast.Sub):
                out = x - y
            elif isinstance(node.op, ast.Mult):
                out = x * y
            elif isinstance(node.op, (ast.Div, ast.Mod)):
                y = np.asarray(y, dtype=float)
                if (y == 0).any():
                    self.warn("Division by zero gives a missing value here", node, "Use safe_div to make that choice explicit.")
                safe = np.where(y == 0, np.nan, y)
                out = x / safe if isinstance(node.op, ast.Div) else np.mod(x, safe)
            else:
                out = np.power(np.asarray(x, dtype=float), y)
        out = np.asarray(out, dtype=float)
        out = np.where(np.isfinite(out), out, np.nan)
        unit = self.unit(node, a, b)
        return Val(float(out) if a.scalar and b.scalar else out, "num", unit, None, longest(a, b))

    def unit(self, node: ast.BinOp, a: Val, b: Val) -> str | None:
        u, v, op = a.unit, b.unit, node.op
        if isinstance(op, (ast.Add, ast.Sub)):
            if u is None or v is None:
                return u or v
            pair, minus = {u, v}, isinstance(op, ast.Sub)
            if pair == {"PSIG", "psi atm"} and not minus:
                return "PSIA"
            if pair <= {"PSIA", "psi atm"} and minus and u == "PSIA":
                return "PSIG" if v == "psi atm" else "psi"
            if u == v:
                return difference_unit(u) if minus else u
            if v == difference_unit(u):
                return u
            if u == difference_unit(v) and not minus:
                return v
            if pair == {"PSIG", "PSIA"}:
                self.warn("This mixes gauge and absolute pressure", node, "Add PATM to the gauge reading first.")
                return "psi"
            self.warn(f"This {'subtracts' if minus else 'adds'} different units: {u} and {v}", node)
            return None
        if isinstance(op, ast.Mult):
            return u if v is None else v if u is None else f"{u}·{v}"
        if isinstance(op, ast.Div):
            if u and u == v:
                if u in ("PSIG", "degF"):
                    self.warn(f"A ratio of {u} readings has no physical meaning", node, "Convert to an absolute scale first.")
                return None
            return u if v is None else f"{u or '1'}/{v}"
        return u if isinstance(op, ast.Mod) else None

    def compare(self, node: ast.AST, a: Val, op: str, b: Val) -> Val:
        texty = {"cat", "state", "text"}
        if a.kind in texty or b.kind in texty:
            if not (a.kind in texty and b.kind in texty) or op not in ("==", "!="):
                raise CalcError("Text can only be compared with == or != to other text", node, 'Write it like WELL == "PUMPING".', "Type")
            for state, other in ((a, b), (b, a)):
                if state.kind == "state" and other.kind == "text" and other.data not in state.extra["names"]:
                    raise CalcError(f'"{other.data}" is not one of this state\'s names', node, "Choose from " + ", ".join(state.extra["names"]) + ".", "Name")
            x, y = a.full(self.n), b.full(self.n)
            unknown = np.array([p is None or q is None for p, q in zip(x, y)], dtype=bool)
            for state, other in ((a, b), (b, a)):  # an UNKNOWN state is neither WARNING nor not WARNING
                if state.kind == "state" and not (other.kind == "text" and other.data == "UNKNOWN"):
                    unknown |= state.data == "UNKNOWN"
            same = np.array([p == q for p, q in zip(x, y)], dtype=float)
        else:
            if a.kind != b.kind or a.kind not in ("num", "bool"):
                raise CalcError("These two are different types, so they cannot be compared", node, "", "Type")
            if a.kind == "num" and a.unit and b.unit and a.unit != b.unit and "psi atm" not in (a.unit, b.unit):
                if {a.unit, b.unit} == {"PSIG", "PSIA"}:
                    self.warn("This compares gauge with absolute pressure", node)
            x, y = a.full(self.n), b.full(self.n)
            unknown, same = np.isnan(x) | np.isnan(y), None
            if op in ("==", "!="):
                same = (x == y).astype(float)
        if op in ("==", "!="):
            out = same if op == "==" else 1 - same
        else:
            with np.errstate(invalid="ignore"):
                out = {"<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[op].astype(float)
        out = np.where(unknown, np.nan, out)
        return Val(out, "bool", None, None, longest(a, b), {"kind": "compare", "a": a, "b": b, "op": op, "text": self.text(node)})

    def text(self, node: ast.AST) -> str:
        """The user's own words for a piece of code."""
        try:
            if node.lineno == node.end_lineno:
                raw = self.lines[node.lineno - 1].encode()[node.col_offset:node.end_col_offset].decode()
            else:
                raw = ast.get_source_segment(self.source, node) or ""
        except (AttributeError, IndexError, TypeError):
            raw = ""
        return re.sub(r"\s+", " ", raw)

    # ------------------------------------------------------------ calls

    def call(self, node: ast.Call, env: dict[str, Val]) -> Val:
        if not isinstance(node.func, ast.Name):
            raise CalcError("Only named functions can be called", node, "", "Syntax")
        name = node.func.id
        if name in self.functions:
            return self.own_function(name, node, env)
        entry = REGISTRY.get(name)
        if entry is None:
            close = difflib.get_close_matches(name, [*REGISTRY, *self.functions], 1, 0.5)
            raise CalcError(f"There is no function called {name}", node, f"Did you mean {close[0]}?" if close else "", "Name")
        special = getattr(self, f"do_{entry.name}", None)
        args = self.bind(entry, node, env)
        out = special(node, **args) if special else entry.impl(self, *args.pop("*", []), **args)
        if isinstance(out, Val) and out.trace is None and out.kind == "bool":
            out.trace = {"kind": "text", "text": self.text(node)}
        return out

    def bind(self, entry: Fn, node: ast.Call, env: dict[str, Val]) -> dict[str, Any]:
        def usage(message: str, where: Any = None) -> CalcError:
            return CalcError(message, where or node, f"Usage: {entry.syntax}", "Arguments")

        params, out = entry.params, {}
        if params and params[0][0].startswith("*"):
            if node.keywords or not node.args:
                raise usage(f"{entry.name} needs plain values")
            return {"*": [self.argument(a, params[0][1][:-1], entry, env) for a in node.args]}
        if len(node.args) > len(params):
            raise usage(f"{entry.name} takes at most {len(params)} inputs")
        given = {params[i][0]: a for i, a in enumerate(node.args)}
        for kw in node.keywords:
            if kw.arg not in {p for p, _, _ in params}:
                raise usage(f"{entry.name} has no input called {kw.arg}", kw.value)
            if kw.arg in given:
                raise usage(f"{kw.arg} is given twice", kw.value)
            given[kw.arg] = kw.value
        for pname, ptype, default in params:
            if pname in given:
                out[pname] = self.argument(given[pname], ptype, entry, env)
            elif default is REQUIRED:
                raise usage(f"{entry.name} is missing {pname}")
            else:
                out[pname] = default
        return out

    def argument(self, node: ast.AST, ptype: str, entry: Fn, env: dict[str, Val]) -> Any:
        if entry.name == "state" and isinstance(node, ast.List):
            return self.rules(node, env)
        if ptype == "span?" and isinstance(node, ast.Constant) and node.value is None:
            return None
        val = self.value(node, env)
        if ptype.startswith("span"):
            if val.kind != "text":
                raise CalcError(f"{entry.name} needs a length of time in quotes", node, 'Write it like "6h".', "Type")
            return Span(val.data, node)
        if ptype == "text":
            if val.kind != "text":
                raise CalcError(f"{entry.name} needs text in quotes here", node, f"Example: {entry.example}", "Type")
            return val.data
        if ptype == "number":
            if val.kind != "num" or not val.scalar:
                raise CalcError(f"{entry.name} needs one plain number here", node, f"Example: {entry.example}", "Type")
            return val.data
        if ptype in ("num", "cond"):
            self.expect(val, "num" if ptype == "num" else "bool", node, entry.name)
        elif ptype == "group":
            self.expect(val, "group", node, entry.name)
        elif val.kind == "group":
            raise CalcError(f"{entry.name} cannot use a group", node, "", "Type")
        return val

    def own_function(self, name: str, node: ast.Call, env: dict[str, Val]) -> Val:
        if name in self.calls:
            raise CalcError(f"{name} calls itself, which is not allowed", node, "", "Limit")
        made = self.functions[name]
        names = [a.arg for a in made.args.args]
        if len(node.args) > len(names):
            raise CalcError(f"{name} takes {len(names)} inputs", node, "", "Arguments")
        inner = {n: self.value(a, env) for n, a in zip(names, node.args)}
        for kw in node.keywords:
            if kw.arg not in names or kw.arg in inner:
                raise CalcError(f"{name} has no free input called {kw.arg}", node, "", "Arguments")
            inner[kw.arg] = self.value(kw.value, env)
        for n, default in zip(names[::-1], made.args.defaults[::-1]):
            if n not in inner:
                inner[n] = self.value(default, {})
        missing = [n for n in names if n not in inner]
        if missing:
            raise CalcError(f"{name} is missing {', '.join(missing)}", node, f"Usage: {name}({', '.join(names)})", "Arguments")
        self.calls.append(name)
        try:
            for step in made.body[:-1]:
                self.statement(step, inner)
            if made.body[-1].value is None:
                raise CalcError(f"{name} returns nothing", made.body[-1], "", "Syntax")
            return self.value(made.body[-1].value, inner)
        finally:
            self.calls.pop()

    # ------------------------------------------------------------ functions that need the engine

    def do_tag(self, node: ast.Call, device: Val, field: str) -> Val:
        raw = device.data if device.scalar else None
        try:
            number = int(raw)
        except (TypeError, ValueError):
            raise CalcError("tag needs a device number", node, 'Write it like tag("20001", "F7").', "Binding") from None
        meta = self.data.field.devices.get(number)
        if meta is None:
            raise CalcError(f"There is no device {number}", node, "", "Binding")
        specs = {fid: s for (t, fid), s in self.data.field.specs.items() if t == meta["typeCode"]}
        found = field if field in specs else next((f for f, s in specs.items() if s["title"].lower() == field.lower()), None)
        if found is None:
            close = difflib.get_close_matches(field, [s["title"] for s in specs.values()], 1, 0.4)
            raise CalcError(f'Device {number} has no tag "{field}"', node, f'Did you mean "{close[0]}"?' if close else "", "Binding")
        return self.data.stream(number, found, node)

    def do_calc(self, node: ast.Call, name: str, output: str) -> Val:
        shared = self.shared
        if name == self.name or name in shared.stack:
            raise CalcError("Circular reference: " + " → ".join([*shared.stack, self.name, name]), node, "A calculation cannot use its own result.", "Dependency")
        if name not in shared.results:
            saved = shared.load_saved(name)
            if saved is None:
                raise CalcError(f'There is no saved calculation called "{name}"', node, "", "Dependency")
            if len(shared.stack) >= LIMITS["chained"]:
                raise CalcError("Too many calculations chained together", node, "", "Limit")
            shared.stack.append(self.name)
            try:
                shared.results[name] = Runner(saved[0], self.data, saved[1], name, shared).run()
            except CalcError as error:
                raise CalcError(f'"{name}" has an error on line {error.line}: {error.message}', node, error.hint, "Dependency") from None
            finally:
                shared.stack.pop()
        found = shared.results[name].outputs
        if output not in found:
            raise CalcError(f'"{name}" has no output called "{output}"', node, "It has " + ", ".join(found) + ".", "Dependency")
        val = found[output]
        return Val(val.data, val.kind, val.unit, output, val.lookback, val.trace, val.extra)

    def do_group(self, node: ast.Call, **args: Any) -> Val:
        field, wells = self.data.field, set()
        for item in args["*"]:
            if item.data == "all":
                wells |= set(field.wells())
            elif item.data == "compressor":
                mine = field.device_for("CMP", self.data.well)
                wells |= {w for w in field.wells() if field.device_for("CMP", w) == mine}
            elif isinstance(item.data, float) and int(item.data) in field.wells():
                wells.add(int(item.data))
            else:
                raise CalcError(f"{item.data} is not a group or a well number", node, 'Use "compressor", "all" or well numbers.', "Binding")
        return Val(sorted(wells), "group")

    def do_parameter(self, node: ast.Call, label: str, default: float, unit: str | None, min: float | None, max: float | None) -> Val:
        value = self.overrides.get(label, default)
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            raise CalcError(f"{label} must be a number", node, "", "Limit")
        if (min is not None and value < min) or (max is not None and value > max):
            raise CalcError(f"{label} is {value:g}, outside its allowed range", node, f"Allowed: {min if min is not None else 'any'} to {max if max is not None else 'any'}.", "Limit")
        self.parameters[label] = {"label": label, "value": float(value), "default": default, "unit": unit, "min": min, "max": max, "line": node.lineno}
        return Val(float(value), "num", unit)

    def do_output(self, node: ast.Call, name: str, value: Val, unit: str | None, type: str | None) -> Val:
        if name in self.outputs:
            raise CalcError(f'There are two outputs called "{name}"', node, "", "Name")
        if len(self.outputs) >= LIMITS["outputs"]:
            raise CalcError(f"A calculation can publish at most {LIMITS['outputs']} outputs", node, "", "Limit")
        if value.kind in ("text", "group"):
            raise CalcError("Only streams and numbers can be published", node, "", "Type")
        if type is not None and type != "state":
            raise CalcError('type can only be "state"', node, "", "Arguments")
        if type == "state" and value.kind != "state":
            raise CalcError(f'"{name}" is not a state', node, "Build it with state(...).", "Type")
        self.outputs[name] = Val(value.full(self.n), value.kind, unit or value.unit, value.name, value.lookback, value.trace, value.extra)
        return value

    def rules(self, node: ast.List, env: dict[str, Val]) -> list[tuple[str, Val, str]]:
        out = []
        for item in node.elts:
            if not (isinstance(item, ast.Tuple) and len(item.elts) == 2 and isinstance(item.elts[0], ast.Constant) and isinstance(item.elts[0].value, str)):
                raise CalcError("Each rule is a name and a condition", item, 'Write it like ("WARNING", X > 25).', "Syntax")
            condition = self.value(item.elts[1], env)
            self.expect(condition, "bool", item.elts[1], "A state rule")
            out.append((item.elts[0].value, condition, self.text(item.elts[1])))
        if not out:
            raise CalcError("A state needs at least one rule", node, "", "Syntax")
        return out

    def do_state(self, node: ast.Call, name: str, rules: Any, min_dwell: Span | None) -> Val:
        if not isinstance(rules, list):
            raise CalcError("rules must be a list", node, 'Write rules=[("LOW", X < 5), ("NORMAL", True)].', "Syntax")
        dwell = min_dwell.steps if min_dwell else 0
        columns = [cond.full(self.n).tolist() for _, cond, _ in rules]
        out, why, current, since = [], [], None, 0
        for i in range(self.n):
            pick, blocked = None, None
            for r, column in enumerate(columns):
                v = column[i]
                if v == 1:
                    pick = r
                    break
                if v != v and blocked is None:
                    blocked = r
            if blocked is not None or pick is None:
                out.append("UNKNOWN")
                why.append(("blocked", blocked) if blocked is not None else ("none", None))
                continue  # the confirmed state is remembered, so a gap is never read as a recovery
            if current is None or rules[pick][0] == rules[current][0] or pick < current or i - since >= dwell:
                if current is None or rules[pick][0] != rules[current][0]:
                    since = i
                current = pick
                why.append(("rule", pick))
            else:
                why.append(("dwell", pick))
            out.append(rules[current][0])
        names = list(dict.fromkeys([*(r[0] for r in rules), "UNKNOWN"]))
        data = np.empty(self.n, dtype=object)
        data[:] = out
        val = Val(data, "state", None, None, longest(*(c for _, c, _ in rules)), None,
                  {"title": name, "rules": rules, "names": names, "why": why, "dwell": min_dwell})
        self.states.append(val)
        self.styles[id(val)] = {}
        return val

    def state_of(self, val: Val, node: ast.Call) -> Val:
        if val.kind != "state":
            raise CalcError("This needs a state", node, "Build it with state(...).", "Type")
        return next(s for s in self.states if s.data is val.data) if any(s.data is val.data for s in self.states) else val

    def do_state_style(self, node: ast.Call, state: Val, name: str, color: str | None, severity: float | None) -> Val:
        target = self.state_of(state, node)
        if name not in target.extra["names"]:
            raise CalcError(f'"{name}" is not one of this state\'s names', node, "Choose from " + ", ".join(target.extra["names"]) + ".", "Name")
        if color is not None and not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            raise CalcError(f'"{color}" is not a color', node, 'Write it like "#F97316".', "Syntax")
        self.styles.setdefault(id(target), {})[name] = {"color": color, "severity": severity}
        return state

    def do_overlay_state(self, node: ast.Call, state: Val, style: str | None, show_transitions: Any, show_thresholds: Any) -> Val:
        if style not in (None, "background", "ribbon", "background_and_ribbon"):
            raise CalcError(f'"{style}" is not an overlay style', node, 'Use "background", "ribbon" or "background_and_ribbon".', "Arguments")
        on = lambda v: v is None or bool(v.data)
        self.overlays.append({"state": self.state_of(state, node), "style": style or "background_and_ribbon",
                              "transitions": on(show_transitions), "thresholds": on(show_thresholds)})
        return state

    def do_alarm(self, node: ast.Call, name: str, when: Val, message: str | None, severity: float | None,
                 enter_for: Span | None, clear_for: Span | None, acknowledge: Any) -> Val:
        if any(a["name"] == name for a in self.alarms):
            raise CalcError(f'There are two alarms called "{name}"', node, "", "Name")
        confirmed = REGISTRY["hold_for"].impl(self, when, enter_for or Span("1obs"), clear_for)
        events, start, gaps = [], None, 0
        data = confirmed.data.tolist()
        for i, v in enumerate(data):
            if start is None and v == 1:
                start, gaps = i, 0
            elif start is not None and v == 0:
                events.append((start, i, gaps))
                start = None
            elif start is not None and v != v:
                gaps += 1
        if start is not None:
            events.append((start, None, gaps))
        self.alarms.append({"name": name, "when": when, "message": message or "", "severity": severity, "events": events,
                            "acknowledge": bool(acknowledge is not None and acknowledge.data), "last_known": data[-1] == data[-1]})
        return confirmed


# ---------------------------------------------------------------- explaining a result

def label(val: Val, fallback: str = "value") -> str:
    return val.name or (show(val.data, val.unit) if val.scalar else fallback)


def because(cond: Val, i: int, depth: int = 0) -> str:
    """Plain words for why a condition is true, false or unknown at one time."""
    t, now = cond.trace, cond.at(i)
    if t is None or depth > 6:
        return f"{cond.name or 'the condition'} is {show(now)}"
    kind = t["kind"]
    if kind == "hysteresis":
        x, unit = t["x"], t["x"].unit
        name, seen = label(x), x.at(i)
        up, down = ("at or above", "at or below") if t["high"] else ("at or below", "at or above")
        enter, clear = show(t["enter"].at(i), unit), show(t["clear"].at(i), unit)
        lasted = lambda span: f" for {span.text}" if span else ""
        if seen is None:
            return f"{name} is missing"
        if now is None:
            return f"{name} is {show(seen, unit)} and has not yet settled past either limit ({enter} to turn on, {clear} to turn off)"
        if now:
            first = f"{name} stayed {up} {enter}{lasted(t['enter_for'])}" if t["up"][i] >= t["on"] else f"{name} has not yet stayed {down} {clear}{lasted(t['clear_for'])}"
            return f"{first} (now {show(seen, unit)})"
        first = f"{name} stayed {down} {clear}{lasted(t['clear_for'])}" if t["down"][i] >= t["off"] else f"{name} has not stayed {up} {enter}{lasted(t['enter_for'])}"
        return f"{first} (now {show(seen, unit)})"
    if kind == "compare":
        a, b = t["a"], t["b"]
        if a.at(i) is None or b.at(i) is None:
            return f"{label(a if a.at(i) is None else b, t['text'])} is missing"
        if b.scalar and b.kind != "num":
            return f"{label(a, t['text'])} is {show(a.at(i))}"
        right = show(b.at(i), b.unit or a.unit) if b.scalar else f"{label(b)} ({show(b.at(i), b.unit)})"
        words = {">=": "at or above", "<=": "at or below", ">": "above", "<": "below", "==": "equal to", "!=": "different from"}[t["op"]]
        return f"{label(a, t['text'].split(t['op'])[0].strip())} is {show(a.at(i), a.unit)}, {'' if now else 'not '}{words} {right}"
    if kind in ("and", "or"):
        parts = [p for p in t["parts"] if p.at(i) == now] or t["parts"]
        if (kind == "and" and now is False) or (kind == "or" and now):
            parts = parts[:1]  # one is enough to settle it
        if now is None:
            parts = [p for p in t["parts"] if p.at(i) is None][:1]
        return " and ".join(because(p, i, depth + 1) for p in parts)
    if kind == "not":
        return because(t["parts"][0], i, depth + 1)
    if kind == "hold":
        if now is None:
            return because(t["x"], i, depth + 1)
        inner = because(t["x"], i, depth + 1)
        return f"{inner}, and this has lasted {t['enter_for'].text}" if now else f"{inner}, or has not lasted {t['enter_for'].text}"
    if kind == "between":
        x = t["x"]
        return f"{label(x)} is {show(x.at(i), x.unit)}, {'inside' if now else 'outside'} {show(t['low'].at(i))} to {show(t['high'].at(i), x.unit)}"
    if kind == "test":
        return f"{label(t['x'], 'the input')} {'cannot be judged' if now is None else t['text'] if now else t['off']}"
    return f"{t['text']} is {show(now)}"


def why_state(state: Val, i: int) -> str:
    kind, r = state.extra["why"][i]
    rules = state.extra["rules"]
    if kind == "none":
        return "No rule was true."
    text = because(rules[r][1], i)
    if kind == "blocked":
        return f"{rules[r][0]} could not be decided: {text}."
    if kind == "dwell":
        return f"Held for the {state.extra['dwell'].text} minimum. {rules[r][0]} would apply next: {text}."
    if rules[r][1].scalar:
        return "No higher rule was true."
    return f"{text[0].upper()}{text[1:]}."


def why_changed(state: Val, i: int) -> str:
    """Why a state began. Names what ended when the new state is only the leftover."""
    before = state.data[i - 1] if i else None
    kind, r = state.extra["why"][i]
    if i and kind == "rule" and state.extra["why"][i - 1][0] == "rule":
        was = state.extra["why"][i - 1][1]
        if was < r:
            return f"{before} cleared: {because(state.extra['rules'][was][1], i)}."
    return why_state(state, i)


def inputs_at(val: Val, i: int, seen: dict[str, Any], depth: int = 0) -> None:
    """Collect every named value behind a condition."""
    if depth > 8:
        return
    if val.name and val.kind != "state" and val.name not in seen:
        seen[val.name] = {"value": val.at(i), "unit": val.unit}
    t = val.trace or {}
    for part in [*t.get("parts", []), *(t[k] for k in ("x", "a", "b", "enter", "clear", "low", "high") if isinstance(t.get(k), Val))]:
        inputs_at(part, i, seen, depth + 1)


def explain(state: Val, i: int, times: np.ndarray) -> dict[str, Any]:
    data = state.data
    start = i
    while start > 0 and data[start - 1] == data[i]:
        start -= 1
    seen: dict[str, Any] = {}
    rules = []
    for name, cond, text in state.extra["rules"]:
        entry = {"state": name, "condition": text, "result": cond.at(i), "why": "Always true" if cond.scalar else because(cond, i)}
        t = cond.trace or {}
        if t.get("kind") == "hysteresis":
            entry["timer"] = {"above": min(t["up"][i], t["on"]), "above_needed": t["on"], "below": min(t["down"][i], t["off"]), "below_needed": t["off"],
                              "enter": t["enter"].at(i), "clear": t["clear"].at(i), "unit": t["x"].unit}
        inputs_at(cond, i, seen)
        rules.append(entry)
    return {"time": int(times[i]) * 1000, "state": data[i], "previous": data[start - 1] if start else None,
            "since": int(times[start]) * 1000, "hours": (i - start) * STEP / 3600, "why": why_state(state, i),
            "began": why_changed(state, start), "rules": rules, "inputs": seen}


# ---------------------------------------------------------------- packaging results for the page

def intervals(data: np.ndarray) -> list[tuple[int, int]]:
    cuts = [0, *(np.flatnonzero(data[1:] != data[:-1]) + 1).tolist(), len(data)]
    return list(zip(cuts[:-1], cuts[1:]))


def plain(val: Val) -> list[Any]:
    if val.data.dtype == object:
        return val.data.tolist()
    if val.kind == "bool":
        return [None if v != v else v == 1 for v in val.data.tolist()]
    known = np.abs(val.data[np.isfinite(val.data)])
    digits = 6 if len(known) and known.max() >= 1 else 12  # small results keep their digits
    return [None if v != v else v for v in np.round(val.data, digits).tolist()]


def state_report(run: Runner, state: Val, key: str) -> dict[str, Any]:
    style, spare = run.styles.get(id(run.state_of(state, None)), {}), iter(SPARE_COLORS * 10)
    colors = {n: (style.get(n) or {}).get("color") or STATE_COLORS.get(n) or next(spare) for n in state.extra["names"]}
    ms = lambda i: int(run.times[0] + i * STEP) * 1000
    spans, counts = intervals(state.data), {n: 0 for n in state.extra["names"]}
    for a, b in spans:
        counts[state.data[a]] += b - a
    return {"key": key, "title": state.extra["title"], "names": state.extra["names"], "colors": colors,
            "severity": {n: (style.get(n) or {}).get("severity") for n in state.extra["names"]},
            "intervals": [{"start": ms(a), "end": ms(b), "state": state.data[a], "why": why_changed(state, a)} for a, b in spans],
            "share": {n: c / run.n for n, c in counts.items()}, "transitions": len(spans) - 1}


def threshold_lines(state: Val, outputs: dict[str, Val]) -> list[dict[str, Any]]:
    """Enter and clear limits behind a state, tied to the published output they apply to."""
    lines, seen = [], set()

    def visit(cond: Val, name: str, depth: int = 0) -> None:
        t = cond.trace or {}
        x = t.get("x") if t.get("kind") == "hysteresis" else t.get("a") if t.get("kind") == "compare" else None
        if x is not None and not x.scalar and x.kind == "num":
            target = next((k for k, o in outputs.items() if o.data is x.data), None)
            limits = [("enter", t["enter"]), ("clear", t["clear"])] if t["kind"] == "hysteresis" else [("limit", t["b"])]
            for role, limit in limits:
                if target and limit.scalar and (target, role, limit.data) not in seen:
                    seen.add((target, role, limit.data))
                    lines.append({"output": target, "state": name, "role": role, "value": limit.data, "unit": x.unit})
        for part in [*t.get("parts", []), *([t["x"]] if t.get("kind") == "hold" else [])]:
            if depth < 6:
                visit(part, name, depth + 1)
    for name, cond, _ in state.extra["rules"]:
        visit(cond, name)
    return lines


def report(run: Runner) -> dict[str, Any]:
    ms = lambda i: int(run.times[0] + i * STEP) * 1000
    states = {k: v for k, v in run.outputs.items() if v.kind == "state"}
    for s in run.states:  # a state that is built but not published can still be drawn
        if not any(v.data is s.data for v in states.values()):
            states[s.extra["title"]] = s
    key_of = lambda s: next(k for k, v in states.items() if v.data is s.data)
    alarms = []
    for a in run.alarms:
        for start, end, gaps in a["events"]:
            tag = f"{run.name}|{run.data.well}|{a['name']}|{ms(start)}"
            alarms.append({"id": hashlib.sha256(tag.encode()).hexdigest()[:16], "name": a["name"], "message": a["message"], "severity": a["severity"],
                           "needsAck": a["acknowledge"], "start": ms(start), "end": ms(end) if end is not None else None,
                           "hours": ((end if end is not None else run.n) - start) * STEP / 3600, "missing": gaps, "why": because(a["when"], start)})
    return {
        "well": run.data.well, "start": ms(0), "step": STEP * 1000, "count": run.n,
        "outputs": [{"name": k, "variable": v.name, "kind": v.kind, "unit": v.unit, "lookbackHours": v.lookback / 3600,
                     "valid": float(np.mean([x is not None for x in v.data]) if v.data.dtype == object else np.mean(~np.isnan(v.data))),
                     "values": plain(v)} for k, v in run.outputs.items()],
        "states": [state_report(run, v, k) for k, v in states.items()],
        "overlays": [{"state": key_of(o["state"]), "style": o["style"], "transitions": o["transitions"],
                      "thresholds": threshold_lines(o["state"], run.outputs) if o["thresholds"] else []} for o in run.overlays],
        "alarms": sorted(alarms, key=lambda a: a["start"]), "parameters": list(run.parameters.values()),
        "sources": run.data.sources, "uses": sorted(run.shared.results), "warnings": run.warnings,
    }


def evaluate(field: Field, source: str, well: int, params: dict[str, float] | None = None, name: str = "draft",
             load_saved: Callable[[str], tuple[str, dict[str, float]] | None] | None = None, data: WellData | None = None) -> Runner:
    return Runner(source, data or WellData(field, well), params, name, None, load_saved).run()

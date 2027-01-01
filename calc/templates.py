"""The 200 ready-made calculations. The formulas live in templates.json; this turns one into editable code."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from calc.data import ALIASES, DERIVED
from calc.functions import REGISTRY

# Inputs the user is expected to change. All limits are demonstration values, not operating limits.
BINDINGS = {
    "X": "X = TP  # change TP to any measurement",
    "Y": "Y = CP  # change CP to any measurement",
    "B": 'B = WELL == "PUMPING"  # change to any true/false condition',
    "L": 'L = parameter("Low limit", 150)',
    "H": 'H = parameter("High limit", 200)',
    "K": 'K = parameter("Constant", 2)',
    "EPS": 'EPS = parameter("Tolerance", 0.5, min=0)',
    "G": 'G = group("compressor")  # or "all", or well numbers such as group(1, 2, 3)',
}
OVERRIDES = {"B11": {"H": 'H = parameter("One in N readings", 500, min=20, max=2000)'},
             "B33": {"H": 'H = parameter("Limit, in usual ranges", 1.8, min=1, max=5)'},
             "177": {"H": 'H = parameter("Largest hourly change", 15, unit="psi")'},
             "183": {}, "190": {"EPS": 'EPS = parameter("Tolerance", 0.01, min=0)'}}
WORDS = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
TYPES = {"MTR": "Sales meter", "POC": "Rodlift controller", "CMP": "Compressor"}


def names_in(formula: str) -> list[str]:
    return list(dict.fromkeys(WORDS.findall(re.sub(r'"[^"]*"', "", formula))))


def equipment(names: list[str]) -> list[str]:
    found, todo = set(), list(names)
    while todo:
        name = todo.pop()
        if name in DERIVED:
            todo += names_in(DERIVED[name])
        elif name in ALIASES:
            found.add(ALIASES[name].split(".")[0])
    return sorted(TYPES[t] for t in found)


def code_for(t: dict[str, Any]) -> str:
    bindings = BINDINGS | OVERRIDES.get(t["id"], {})
    lines = [f"# {t['id']} {t['name']}", f"# {t['description']}"]
    lines += [bindings[n] for n in names_in(t["formula"]) if n in bindings]
    variable = re.sub(r"[^A-Z0-9]+", "_", t["name"].upper()).strip("_")
    lines.append(f"{variable} = {t['formula']}")
    unit = f', unit="{t["unit"]}"' if t["unit"] else ""
    lines.append(f'output("{t["name"]}", {variable}{unit})')
    return "\n".join(lines) + "\n"


@lru_cache(maxsize=1)
def catalog() -> list[dict[str, Any]]:
    out = []
    here = Path(__file__).parent
    shipped = [("Default", "templates.json"), ("Beta", "beta.json"), ("Beta", "beta_more.json")]
    for library, t in [(name, t) for name, file in shipped for t in json.loads((here / file).read_text(encoding="utf-8"))]:
        names = names_in(t["formula"])
        functions = list(dict.fromkeys(REGISTRY[n].name for n in names if n in REGISTRY))
        card = here / "code_cards" / f"{t['id']}.json"
        out.append(t | {"library": library, "tip": t.get("tip"), "preload": t.get("preload"),
            "code_card": json.loads(card.read_text(encoding="utf-8")) if card.exists() else None,
            "one_stream": "X" in names and not {"Y", "B", "G"} & set(names) and not any(n in ALIASES or n in DERIVED for n in names),
            "code": code_for(t), "functions": functions, "inputs": [n for n in names if n in ALIASES or n in DERIVED],
            "choices": [n for n in names if n in BINDINGS], "equipment": equipment(names) or ["Any"],
            "windows": list(dict.fromkeys(re.findall(r'"(\d+(?:m|h|d))"', t["formula"]))),
            "limitations": [f"{f}: {REGISTRY[f].caution}" for f in functions if REGISTRY[f].caution], "version": 1})
    from calc.library import demo
    for item in out:
        item["demo"] = demo(item["code"]) if item["one_stream"] else None
    return out

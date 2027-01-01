"""Calculated streams: a saved calculation that behaves like any measured stream.

Give a piece of code a name and its first output becomes a stream. Charts, formulas, the builder and other calculated streams
can all use that name. Nothing is stored except the code, so a stream follows the well on screen and is never out of date.
"""
from __future__ import annotations

import ast
import json
import re
from typing import Any, Callable

from fastapi import Body, HTTPException, Path
from pydantic import BaseModel, FiniteFloat
from pydantic import Field as Limit

from calc.data import DERIVED, WellData
from calc.engine import LIMITS, Runner, parse
from calc.functions import REGISTRY
from calc.values import CalcError

NAME = r"^[A-Za-z][A-Za-z0-9_]{1,39}$"
TAKEN = {"X", "Y", "B", "L", "H", "K", "EPS", "G", "AND", "OR", "NOT", "TRUE", "FALSE", "NONE"}  # the library's own placeholders
BUILT_IN = {"DP": ("Tubing minus casing pressure", "PSIG"), "LOADSPAN": ("Peak minus minimum rod load", "lbf"),
            "RATIO": ("Compression ratio", ""), "QBASE": ("Flow rate, 7-day average", "MCF/D")}


class Stream(BaseModel, extra="forbid"):
    name: str = Limit(pattern=NAME)
    source: str = Limit(min_length=1, max_length=LIMITS["characters"])
    params: dict[str, FiniteFloat] = Limit(default_factory=dict, max_length=200)
    title: str = Limit("", max_length=80)
    description: str = Limit("", max_length=1000)
    well: int = Limit(1, ge=1, le=25)


EXAMPLE = {"name": "TP_DISTANCE", "title": "Tubing distance", "source": 'X = TP\nD = distance(X, "7d")\noutput("Distance", D)', "params": {}, "description": "", "well": 3}


class Streams:
    """The saved definitions, in the same file as saved calculations."""

    def __init__(self, storage: Any):
        self.storage = storage

    def all(self) -> dict[str, dict[str, Any]]:
        with self.storage.open() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'my_stream'").fetchone():
                return {}
            return {r["name"]: json.loads(r["body"]) for r in db.execute("SELECT name, body FROM my_stream ORDER BY name")}

    def put(self, item: dict[str, Any]) -> None:
        with self.storage.open() as db:
            db.execute("CREATE TABLE IF NOT EXISTS my_stream (name TEXT PRIMARY KEY, body TEXT NOT NULL)")
            db.execute("INSERT INTO my_stream (name, body) VALUES (:name, :body) ON CONFLICT (name) DO UPDATE SET body = excluded.body",
                       {"name": item["name"], "body": json.dumps(item)})

    def drop(self, name: str) -> None:
        with self.storage.open() as db:
            db.execute("DELETE FROM my_stream WHERE name = :name", {"name": name})


def names_used(source: str) -> set[str]:
    """Every outside name a piece of code reads. Names it sets itself do not count."""
    tree = parse(source)
    read = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    return read - {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)} - REGISTRY.keys()


def inputs(source: str, made: dict[str, dict[str, Any]], seen: frozenset[str] = frozenset()) -> list[str]:
    """The measured streams at the bottom of the chain."""
    found: set[str] = set()
    for name in names_used(source):
        if name in made and name not in seen:
            found |= set(inputs(made[name]["source"], made, seen | {name}))
        elif name in DERIVED:
            found |= set(inputs(DERIVED[name], made, seen))
        elif name not in made:
            found.add(name)
    return sorted(found)


def resolve(data: WellData, name: str) -> Any:
    """A measured, built-in or calculated stream by name. None when nothing has that name."""
    val = data.alias(name)
    if val is not None:
        return val
    if name not in DERIVED and name not in getattr(data.field, "made", dict)():
        return None
    return Runner(f'output("value", {name})', data).run().outputs["value"]


def tags(made: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Entries for the streams list, shaped like the measured tags."""
    base = {"type": "CALC", "group": "Calculated", "kind": "num"}
    return [base | {"names": [n], "field": n, "title": title, "unit": unit, "built_in": True, "source": f'output("{n}", {DERIVED[n]})', "params": {}, "uses": [],
                    "inputs": inputs(DERIVED[n], made)} for n, (title, unit) in BUILT_IN.items()] + [
        base | {"names": [n], "field": n, "title": s["title"] or n, "unit": s["unit"], "kind": s["kind"], "built_in": False, "description": s["description"],
                "source": s["source"], "params": s["params"], "uses": sorted(names_used(s["source"]) & made.keys()), "inputs": inputs(s["source"], made)}
        for n, s in made.items()]


def mount_streams(router: Any, field: Any, storage: Callable[[], Any], only: Callable[..., list]) -> None:
    field.made = lambda: Streams(storage()).all()

    def check(body: Stream, old: str | None = None) -> dict[str, Any]:
        made = Streams(storage()).all()
        if body.name != old and (body.name in made or body.name in field.names or body.name in DERIVED or body.name in REGISTRY or body.name.upper() in TAKEN
                                 or body.name.lower() in {n.lower() for n in made}):
            raise HTTPException(409, f"{body.name} is already in use. Pick another name.")
        item = {"name": body.name, "title": body.title.strip(), "description": body.description, "source": body.source, "params": body.params}
        try:
            runner = Runner(body.source, WellData(field, body.well), body.params, body.name, None, storage().saved_code)
            runner.shared.made = made | {body.name: item}
            runner.shared.making.append(body.name)
            outputs = runner.run().outputs
            if not outputs:
                raise CalcError("Nothing is published, so there is no stream to save", None, 'End with a line such as output("D", D).')
            first = next(iter(outputs.values()))
            if first.kind not in ("num", "bool", "cat"):
                raise CalcError("A state cannot be a stream", None, "Publish the number or the true/false behind it first.", "Type")
        except CalcError as error:
            raise HTTPException(422, error.as_dict()) from None
        return item | {"kind": first.kind, "unit": first.unit or ""}

    def users(name: str) -> list[str]:
        word = re.compile(rf"\b{re.escape(name)}\b")
        return sorted([n for n, s in Streams(storage()).all().items() if n != name and name in names_used(s["source"])]
                      + [c["name"] for c in storage().list() if word.search(c["source"])])

    def entry(name: str) -> dict[str, Any]:
        found = next((t for t in tags(Streams(storage()).all()) if t["names"] == [name] and not t["built_in"]), None)
        if found is None:
            raise HTTPException(404, f"There is no calculated stream called {name}")
        return found

    @router.get("/streams", dependencies=only())
    def list_streams() -> dict[str, Any]:
        """Calculated streams, built-in ones first."""
        return {"streams": tags(Streams(storage()).all())}

    @router.post("/streams", dependencies=only(), status_code=201)
    def create_stream(body: Stream = Body(examples=[EXAMPLE])) -> dict[str, Any]:
        """Save code as a stream. Its first output is the stream. Any formula can then use the name."""
        Streams(storage()).put(check(body))
        return entry(body.name)

    @router.put("/streams/{name}", dependencies=only())
    def change_stream(name: str = Path(pattern=NAME), body: Stream = Body(examples=[EXAMPLE])) -> dict[str, Any]:
        """Change the code behind a stream. Everything that uses it follows. The name cannot change."""
        entry(name)
        if body.name != name:
            raise HTTPException(422, "A stream keeps its name. Save a new one instead.")
        Streams(storage()).put(check(body, name))
        return entry(name)

    @router.delete("/streams/{name}", dependencies=only())
    def delete_stream(name: str = Path(pattern=NAME)) -> dict[str, Any]:
        """Delete a stream that nothing else uses."""
        entry(name)
        if used := users(name):
            raise HTTPException(409, f"{name} is used by {', '.join(used)}. Change those first.")
        Streams(storage()).drop(name)
        return {"deleted": name}

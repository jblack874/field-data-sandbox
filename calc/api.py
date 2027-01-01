"""Web routes for the workbench. All of them need the same token as the rest of the API."""
from __future__ import annotations

import ast
import re
import time
from typing import Annotated, Any, Callable, Literal

import numpy as np
from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, FiniteFloat, Field as Limit

from calc.data import DERIVED, Field, WellData
from calc.engine import LIMITS, Runner, evaluate, explain, parse, plain, references, report
from calc.functions import REGISTRY
from calc.storage import NameTaken, Storage
from calc.templates import catalog
from calc.library import mine
from calc.market import TICKERS, MarketData, in_bars
from calc.routes import example, mount, only
from calc.streams import mount_streams, resolve
from calc.streams import tags as calculated_tags
from live.web import tag_names
from calc.values import STEP, CalcError

Params = Annotated[dict[str, float], Limit(default_factory=dict, max_length=200)]
Source = Annotated[str, Limit(max_length=LIMITS["characters"] * 2)]
Name = Annotated[str, Limit(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]*\S[^\x00-\x1f]*$")]


class Code(BaseModel):
    source: Source
    params: Params
    name: str = Limit("draft", max_length=80)
    well: int = 1
    market: Literal["hourly", "daily"] | None = None  # run on saved prices instead of a well


class Moment(Code):
    state: str = Limit(max_length=200)
    time: int


class Apply(BaseModel, extra="forbid", strict=True):
    stream: str = Limit(min_length=1, max_length=80, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    params: dict[str, FiniteFloat] = Limit(default_factory=dict, max_length=200)
    well: int = Limit(1, ge=1, le=25)
    market: Literal["hourly", "daily"] | None = None


class Tip(BaseModel, extra="forbid"):
    high: str = Limit("", max_length=1000)
    low: str = Limit("", max_length=1000)
    misleads: str = Limit("", max_length=1000)
    history: str = Limit("", max_length=1000)


class Formula(BaseModel, extra="forbid"):
    name: Name
    formula: str = Limit(min_length=1, max_length=4000)
    description: str = Limit("", max_length=1000)
    unit: str = Limit("", max_length=80)
    tip: Tip | None = None


FORMULA_EXAMPLE = {
    "name": "My fast RSI", "formula": "rsi(X, 6)", "unit": "", "description": "Share moving upward.",
    "tip": {"high": "Most moves were upward.", "low": "Most moves were downward.",
            "history": "Six changes", "misleads": "Can stay near an extreme."},
}


class Pair(BaseModel):
    a: Code
    b: Code
    well: int = 1


class Saved(BaseModel):
    name: Name
    description: str = Limit("", max_length=1000)
    source: Source
    params: Params
    note: str = Limit("", max_length=300)


class Layout(BaseModel):
    name: Name
    body: dict[str, Any]


class Acknowledge(BaseModel):
    calculation: Name


class Bundle(BaseModel):
    calculations: list[Saved] = Limit(max_length=500)


def fixed_devices(source: str) -> list[str]:
    """Devices named with tag(...). They stay the same on every well."""
    return sorted({str(n.args[0].value) for n in ast.walk(parse(source)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                   and n.func.id == "tag" and n.args and isinstance(n.args[0], ast.Constant)})


def state_stats(run: Runner, result: dict[str, Any], state: dict[str, Any] | None) -> dict[str, Any]:
    hours = [a["hours"] for a in result["alarms"]]
    return {"transitions": state["transitions"] if state else 0, "share": state["share"] if state else {}, "alarms": len(hours),
            "openAlarms": sum(a["end"] is None for a in result["alarms"]), "meanAlarmHours": sum(hours) / len(hours) if hours else 0,
            "longestAlarmHours": max(hours, default=0), "readings": run.n}


def make_router(check: Callable[[str, str | None], str], field: Field, storage: Callable[[], Storage]) -> APIRouter:
    def signed_in(companyId: str = Query(examples=["000"]),
                  token: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))) -> None:
        check(companyId, f"Bearer {token.credentials}" if token else None)

    router = APIRouter(prefix="/sandbox", dependencies=[Depends(signed_in)])

    def run(code: Code, well: int | None = None, data: WellData | None = None) -> Runner:
        if code.market and data is None:
            data = MarketData(code.market, lambda: field.made("finance"))
        return evaluate(field, code.source, code.well if well is None else well, code.params, code.name, storage().saved_code, data)

    def found(calc_id: int, revision: int | None = None) -> dict[str, Any]:
        row = storage().get(calc_id, revision)
        if row is None:
            raise HTTPException(404, "No such calculation or revision")
        return row

    def run_saved(calc_id: int, revision: int | None, well: int) -> tuple[dict[str, Any], Runner]:
        row = found(calc_id, revision)
        try:
            return row, run(Code(source=row["source"], params=row["params"], name=row["name"], well=well))
        except CalcError as error:
            raise HTTPException(422, error.as_dict()) from None

    # ------------------------------------------------------------ reference

    mount(router, field, storage)
    mount_streams(router, field, storage, only)

    @router.get("/functions", dependencies=only(), responses=example({"functions": [
        {"name": "rsi", "library": "Beta", "example": "rsi(TP, 6)"}]}))
    def functions() -> dict[str, Any]:
        return {"functions": [f.as_dict() for f in {f.name: f for f in REGISTRY.values()}.values()]}

    @router.get("/formulas", dependencies=only(), responses=example({"formulas": [
        {"id": "B04", "name": "Resistance Band", "library": "Beta", "one_stream": True}]}))
    def formulas() -> dict[str, Any]:
        return {"formulas": catalog() + mine(storage())}

    @router.post("/formulas", dependencies=only())
    def create_formula(body: Formula = Body(examples=[FORMULA_EXAMPLE])):
        """Check and save one expression that uses X as its only stream."""
        return mine(storage(), "create", body=body)

    @router.put("/formulas/{formula_id}", dependencies=only())
    def update_formula(formula_id: str = Path(examples=["my-3"]),
                       body: Formula = Body(examples=[FORMULA_EXAMPLE])):
        """Replace a formula in Mine. Shipped formulas are protected."""
        return mine(storage(), "update", formula_id, body)

    @router.delete("/formulas/{formula_id}", dependencies=only(), responses=example({"deleted": "my-3"}))
    def delete_formula(formula_id: str = Path(examples=["my-3"])):
        """Remove a formula from Mine."""
        return mine(storage(), "delete", formula_id)

    @router.post("/formulas/{formula_id}/apply", dependencies=only())
    def apply(formula_id: str = Path(examples=["B04"]),
              body: Apply = Body(examples=[{"stream": "TP", "well": 3, "params": {}}])) -> dict[str, Any]:
        """Runs a single-stream library formula on one stream, and hands back the code it ran."""
        pack = mine(storage()) if formula_id.startswith("my-") else catalog()
        t = next((t for t in pack if t["id"] == formula_id), None)
        if t is None:
            raise HTTPException(404, "No formula with that id")
        if body.market:
            known = body.stream in TICKERS or body.stream in field.made("finance")
        else:
            known = body.stream in field.names or body.stream in DERIVED or body.stream in field.made()
        if not t["one_stream"] or not known:
            message = f"There is no stream called {body.stream}" if t["one_stream"] else f"{t['name']} needs more than one stream"
            return {"ok": False, "errors": [CalcError(message, None, "", "Binding").as_dict()], "stream": body.stream, "code": t["code"]}
        code = re.sub(r"(?m)^X = TP\b.*$", f"X = {body.stream}", t["code"])
        result = preview(Code(source=code, params=body.params, name=t["name"], well=body.well, market=body.market))
        if result["ok"] and body.params.keys() - {p["label"] for p in result["parameters"]}:
            raise HTTPException(422, "Use the parameter labels shown by this formula.")
        return result | {"stream": body.stream, "code": code}

    @router.get("/workbench", dependencies=only(), responses=example({
        "tags": [{"names": ["BT_STEADY"], "group": "Beta test bench"}], "wells": [{"well": 3}]}))
    def workbench() -> dict[str, Any]:
        names: dict[str, list[str]] = {}
        for name, target in field.names.items():
            names.setdefault(target, []).append(name)
        tags = [{"names": names[f"{t}.{f}"], "type": t, "field": f, "title": s["title"], "unit": s["unit"],
                 "kind": {"NUMBER": "num", "BOOLEAN": "bool"}.get(s["dataType"], "cat")} for (t, f), s in field.specs.items()]
        wells = [{"well": w, "name": field.devices[20000 + w]["name"].removesuffix(" POC"),
                  "devices": {t: field.device_for(t, w) for t in ("MTR", "POC", "CMP", "TST")}} for w in field.wells()]
        for tag in tags:
            if tag["type"] == "TST":
                tag["group"] = "Beta test bench"
        return {"tags": tags + calculated_tags(field.made()), "derived": DERIVED, "wells": wells, "limits": LIMITS}

    @router.get("/series", dependencies=only("well", "tags"))
    def series(well: int = Query(ge=1, le=25, examples=[3]),
               tags: str = Query(min_length=1, max_length=4096, examples=["TP,BT_GAPS"])) -> dict[str, Any]:
        try:
            data = WellData(field, well)
            out = {}
            for name in tag_names(tags):
                val = resolve(data, name)
                if val is None:
                    raise HTTPException(400, f"No measurement called {name}")
                out[name] = {"kind": val.kind, "unit": val.unit, "values": plain(val)}
        except CalcError as error:
            raise HTTPException(400, error.message) from None
        return {"start": data.start * 1000, "step": STEP * 1000, "count": data.n, "series": out}

    # ------------------------------------------------------------ running code

    @router.post("/calculations/preview")
    def preview(code: Code) -> dict[str, Any]:
        began = time.perf_counter()
        try:
            done = run(code)
        except CalcError as error:
            return {"ok": False, "errors": [error.as_dict()]}
        result = in_bars(report(done)) if code.market else report(done)
        seen = storage().acknowledged()
        for a in result["alarms"]:
            a["acknowledged"] = seen.get(a["id"])
        return {"ok": True, "errors": [], "milliseconds": round((time.perf_counter() - began) * 1000, 1), **result}

    @router.post("/states/explain")
    def why(moment: Moment) -> dict[str, Any]:
        try:
            done = run(moment)
        except CalcError as error:
            raise HTTPException(422, error.as_dict()) from None
        state = done.outputs.get(moment.state) or next((s for s in done.states if s.extra["title"] == moment.state), None)
        if state is None or state.kind != "state":
            raise HTTPException(404, "No such state")
        i = int((moment.time // 1000 - done.data.start) // STEP)
        if not 0 <= i < done.n:
            raise HTTPException(400, "That time is outside the data")
        return explain(state, i, done.times)

    @router.post("/calculations/fleet")
    def fleet(code: Code) -> dict[str, Any]:
        """The same code on every well. Names such as TP follow each well."""
        if code.market:
            raise HTTPException(422, "Prices have no wells to compare")
        rows, fixed = [], []
        for well in field.wells():
            row: dict[str, Any] = {"well": well, "name": field.devices[20000 + well]["name"].removesuffix(" POC")}
            try:
                fixed = fixed_devices(code.source)
                done = run(code, well)
                result = report(done)
                state = result["states"][0] if result["states"] else None
                row |= {"ok": True, **state_stats(done, result, state),
                        "latest": state["intervals"][-1] | {"color": state["colors"][state["intervals"][-1]["state"]]} if state else None,
                        "strip": [[i["start"], i["end"], state["colors"][i["state"]], i["state"]] for i in state["intervals"]] if state else [],
                        "values": [{"name": o["name"], "unit": o["unit"], "value": o["values"][-1]} for o in result["outputs"] if o["kind"] == "num"]}
            except CalcError as error:
                row |= {"ok": False, "error": error.message}
            rows.append(row)
        return {"wells": rows, "fixedDevices": fixed}

    @router.post("/calculations/compare")
    def compare(pair: Pair) -> dict[str, Any]:
        sides, runs, columns = [], [], []
        for label, code in (("A", pair.a), ("B", pair.b)):
            began = time.perf_counter()
            try:
                done = run(code, pair.well)
            except CalcError as error:
                raise HTTPException(422, error.as_dict() | {"side": label}) from None
            result = report(done)
            runs.append((done, result))
            sides.append({"milliseconds": round((time.perf_counter() - began) * 1000, 1)})
        shared = next((s["key"] for s in runs[0][1]["states"] if any(s["key"] == o["key"] for o in runs[1][1]["states"])), None)
        for side, (done, result) in zip(sides, runs):
            state = next((s for s in result["states"] if s["key"] == shared or shared is None), None)
            side |= state_stats(done, result, state) | {"state": state}
            if state:
                column = np.empty(done.n, dtype=object)
                for i in state["intervals"]:
                    a, b = ((i[k] // 1000 - done.data.start) // STEP for k in ("start", "end"))
                    column[a:b] = i["state"]
                columns.append(column)
        differ, share = [], None
        if len(columns) == 2:
            both = np.array([f"{x}\n{y}" for x, y in zip(*columns)], dtype=object)
            cuts = [0, *(np.flatnonzero(both[1:] != both[:-1]) + 1).tolist(), len(both)]
            start = runs[0][0].data.start
            differ = [{"start": (start + a * STEP) * 1000, "end": (start + b * STEP) * 1000, "a": columns[0][a], "b": columns[1][a]}
                      for a, b in zip(cuts[:-1], cuts[1:]) if columns[0][a] != columns[1][a]]
            share = float(np.mean(columns[0] != columns[1]))
        numbers = []
        for name, x in runs[0][0].outputs.items():
            y = runs[1][0].outputs.get(name)
            if x.kind == "num" and y is not None and y.kind == "num":
                gap = np.abs(x.data - y.data)
                gap = gap[~np.isnan(gap)]
                numbers.append({"name": name, "unit": x.unit, "mean": float(gap.mean()) if len(gap) else None, "largest": float(gap.max()) if len(gap) else None})
        return {"a": sides[0], "b": sides[1], "state": shared, "disagreements": differ, "disagreeShare": share, "numbers": numbers}

    # ------------------------------------------------------------ saved calculations

    def is_valid(body: Saved) -> bool:
        try:
            run(Code(source=body.source, params=body.params, name=body.name))
            return True
        except CalcError as error:
            if error.category == "Dependency":  # a loop would break every calculation in it
                raise HTTPException(422, error.as_dict()) from None
        try:  # code written on the Finance side uses tickers
            run(Code(source=body.source, params=body.params, name=body.name, market="daily"))
            return True
        except CalcError:
            return False

    @router.get("/calculations")
    def saved() -> dict[str, Any]:
        rows = storage().list()
        uses = {r["name"]: references(r["source"]) for r in rows}
        return {"calculations": [{k: v for k, v in r.items() if k != "source"} | {
            "uses": uses[r["name"]], "usedBy": sorted(n for n, u in uses.items() if r["name"] in u)} for r in rows]}

    @router.post("/calculations", status_code=201)
    def create(body: Saved) -> dict[str, Any]:
        try:
            return found(storage().create(body.name.strip(), body.description, body.source, body.params, body.note, is_valid(body)))
        except NameTaken:
            raise HTTPException(409, f'There is already a calculation called "{body.name}"') from None

    @router.get("/calculations/export")
    def export() -> dict[str, Any]:
        rows = [found(r["id"]) for r in storage().list()]
        return {"calculations": [{k: r[k] for k in ("name", "description", "source", "params")} for r in rows]}

    @router.post("/calculations/import")
    def bring_in(bundle: Bundle) -> dict[str, Any]:
        """Add calculations from an export. A name that already exists is left alone."""
        taken, added, skipped = {r["name"] for r in storage().list()}, [], []
        for item in bundle.calculations:
            if item.name.strip() in taken:
                skipped.append(item.name)
                continue
            try:
                parse(item.source)
                valid = True
            except CalcError:
                valid = False
            storage().create(item.name.strip(), item.description, item.source, item.params, "Imported", valid)
            taken.add(item.name.strip())
            added.append(item.name)
        return {"added": added, "skipped": skipped}

    @router.get("/calculations/{calc_id}")
    def one(calc_id: int, revision: int | None = None) -> dict[str, Any]:
        return found(calc_id, revision)

    @router.put("/calculations/{calc_id}")
    def change(calc_id: int, body: Saved) -> dict[str, Any]:
        old = found(calc_id)
        if old["name"] != body.name.strip():
            users = [r["name"] for r in storage().list() if old["name"] in references(r["source"])]
            if users:
                raise HTTPException(409, f'"{old["name"]}" is used by {", ".join(users)}, so it cannot be renamed')
        try:
            storage().update(calc_id, body.name.strip(), body.description, body.source, body.params, body.note, is_valid(body))
        except NameTaken:
            raise HTTPException(409, f'There is already a calculation called "{body.name}"') from None
        return found(calc_id)

    @router.delete("/calculations/{calc_id}")
    def remove(calc_id: int) -> dict[str, Any]:
        old = found(calc_id)
        users = [r["name"] for r in storage().list() if old["name"] in references(r["source"])]
        if users:
            raise HTTPException(409, f'"{old["name"]}" is used by {", ".join(users)}')
        return {"deleted": storage().delete(calc_id)}

    @router.get("/calculations/{calc_id}/revisions")
    def revisions(calc_id: int) -> dict[str, Any]:
        found(calc_id)
        return {"revisions": storage().revisions(calc_id)}

    @router.get("/calculations/{calc_id}/dependencies")
    def dependencies(calc_id: int, well: int = 1) -> dict[str, Any]:
        row, done = run_saved(calc_id, None, well)
        users = [r["name"] for r in storage().list() if row["name"] in references(r["source"])]
        return {"measurements": done.data.sources, "calculations": sorted(done.shared.results), "usedBy": users}

    @router.get("/calculations/{calc_id}/history")
    def history(calc_id: int, well: int = 1, revision: int | None = None, start: int | None = None, end: int | None = None) -> dict[str, Any]:
        """Every published output. start and end only cut the reply; the calculation always sees all earlier data."""
        row, done = run_saved(calc_id, revision, well)
        a = 0 if start is None else max(0, -(-(start // 1000 - done.data.start) // STEP))
        b = done.n if end is None else min(done.n, max(a, -(-(end // 1000 - done.data.start) // STEP)))
        return {"calculation": row["name"], "revision": row["revision"], "sha256": row["sha256"], "well": well,
                "start": (done.data.start + a * STEP) * 1000, "step": STEP * 1000, "count": b - a,
                "outputs": {k: {"kind": v.kind, "unit": v.unit, "values": plain(v)[a:b]} for k, v in done.outputs.items()}}

    @router.get("/calculations/{calc_id}/latest")
    def latest(calc_id: int, well: int = 1, revision: int | None = None) -> dict[str, Any]:
        row, done = run_saved(calc_id, revision, well)
        return {"calculation": row["name"], "revision": row["revision"], "well": well, "time": int(done.times[-1]) * 1000,
                "outputs": {k: {"kind": v.kind, "unit": v.unit, "value": plain(v)[-1]} for k, v in done.outputs.items()}}

    @router.get("/calculations/{calc_id}/events")
    def events(calc_id: int, well: int = 1, revision: int | None = None) -> dict[str, Any]:
        """State changes and alarms."""
        row, done = run_saved(calc_id, revision, well)
        result, seen = report(done), storage().acknowledged()
        return {"calculation": row["name"], "revision": row["revision"], "well": well,
                "states": {s["key"]: s["intervals"] for s in result["states"]},
                "alarms": [a | {"acknowledged": seen.get(a["id"])} for a in result["alarms"]]}

    # ------------------------------------------------------------ alarms and layouts

    @router.post("/alarms/{event_id}/acknowledge")
    def acknowledge(event_id: str, body: Acknowledge) -> dict[str, Any]:
        """Records that someone saw it. The calculated state never changes because of this."""
        if len(event_id) != 16 or not all(c in "0123456789abcdef" for c in event_id):
            raise HTTPException(400, "Not an alarm event")
        if storage().saved_code(body.calculation) is None:
            raise HTTPException(409, "Save the calculation before acknowledging its alarms")
        return {"id": event_id, "acknowledged": storage().acknowledge(event_id, body.calculation)}

    @router.get("/layouts")
    def layouts() -> dict[str, Any]:
        return {"layouts": storage().layouts()}

    @router.put("/layouts")
    def save_layout(layout: Layout) -> dict[str, Any]:
        if len(str(layout.body)) > 200_000:
            raise HTTPException(413, "That layout is too large")
        storage().save_layout(layout.name.strip(), layout.body)
        return {"saved": layout.name.strip()}

    @router.delete("/layouts")
    def delete_layout(name: str) -> dict[str, Any]:
        return {"deleted": storage().delete_layout(name)}

    return router

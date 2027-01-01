"""Beta table and replay endpoints. The parent router enforces the same sign-in as Workbench."""
from __future__ import annotations

from typing import Any

from fastapi import Body, Depends, Header, HTTPException, Path, Query, Request
from fastapi.responses import StreamingResponse

from db.store import QueryError, Store
from calc import market
from calc.values import CalcError
from live import web


def only(*accepted):
    """Reject spelling mistakes and duplicate settings instead of ignoring them."""
    async def check(request: Request):
        seen = set()
        for key, _ in request.query_params.multi_items():
            if key not in ("companyId", *accepted):
                raise HTTPException(422, f"Unknown setting {key}.")
            if key in seen:
                raise HTTPException(422, f"Give {key} only once.")
            seen.add(key)
    return [Depends(check)]


def example(body):
    return {200: {"content": {"application/json": {"example": body}}}}


def mount(router, field, storage):
    def folder():
        return storage().path.parent

    def read(name, params):
        try:
            return Store(folder() / "beta.db").query(name, params)
        except QueryError as exc:
            code = 503 if str(exc).startswith("Could not read") else 422
            raise HTTPException(code, str(exc)) from None

    @router.get("/testbench", dependencies=only(), responses=example(
        {"device": {"id": 90001, "typeCode": "TST"}, "tags": [{"name": "BT_STEADY", "shape": "Noise only"}]}))
    def testbench():
        """List public synthetic shapes and event times in milliseconds. Event ends are exclusive."""
        return field.bench()[1]

    @router.get("/market", dependencies=only("interval"), responses=example(
        {"interval": "hourly", "saved": False, "commands": market.COMMANDS, "count": 0, "bars": [], "tags": []}))
    def prices(interval: str = Query("hourly", pattern="^(hourly|daily)$")):
        """List the stocks, the streams calculated from them, and the real New York time of every saved bar. Prices stay on this computer."""
        return market.describe(interval, field.made("finance"))

    @router.get("/market/series", dependencies=only("interval", "tags"))
    def price_series(interval: str = Query("hourly", pattern="^(hourly|daily)$"),
                     tags: str = Query(min_length=1, max_length=400, examples=["NVDA,SPY"])):
        """Closes in consecutive slots, adjusted for splits and dividends. Slot i is bar i in GET /market."""
        try:
            return market.series(interval, web.tag_names(tags), lambda: field.made("finance"))
        except CalcError as error:
            raise HTTPException(400, f"{error.message}. {error.hint}".strip()) from None

    @router.get("/queries", dependencies=only(), responses=example({"queries": [Store.catalog()[0]]}))
    def queries():
        """List the questions, named parameters, examples and read-only SQL."""
        catalog = Store.catalog()
        # A fresh sample and a 90-day history can cover different calendar months.
        # Keep each example inside the loaded period, including the one-hour rebuild.
        period = field.bench()[1]
        if period["count"]:
            first = period["start"]
            end = first + period["step"] * period["count"]
            for item in catalog:
                params = item["example"]
                if "at" in params:
                    params["at"] = end
                if "start" in params:
                    length = params["end"] - params["start"]
                    params["start"] = max(first, end - length)
                    params["end"] = end
        return {"queries": catalog}

    @router.post("/queries/{name}", dependencies=only(), responses=example({"name": "Q01", "rows": [], "count": 0}))
    def run_question(name: str = Path(examples=["Q01"]),
                     body: dict[str, Any] = Body(examples=[{"well": 3, "at": 1796688000000}])):
        """Send the named values for one question. The server selects the SQL from its own catalog."""
        if set(body) == {"params"}:
            body = body["params"]
        if not isinstance(body, dict):
            raise HTTPException(422, "Send the parameters as a JSON object.")
        rows = read(name, body)
        return {"name": name, "rows": rows, "count": len(rows)}

    @router.get("/attention", dependencies=only("limit"), responses=example({"assets": [], "count": 0}))
    def attention(limit: int = Query(500, ge=1, le=50_000, examples=[500])):
        """List live field signals at least as rare as 1 in 500, rarest first."""
        assets = read("Q04", {"rarity": 500})[:limit]
        for row in assets:
            n = row["band_rarity"]
            reason = f"The band was this extreme about once in {n:,.0f} readings."
            if row["needs_attention"]:
                reason += " It has stayed rare for at least 30 minutes."
            row["reason"] = reason
        return {"assets": assets, "count": len(assets)}

    @router.get("/stream", dependencies=only("well", "tags", "speed", "mode"), response_class=StreamingResponse,
                responses={200: {"content": {"text/event-stream": {
                    "example": web.event("hello", {"start": 1796083200000, "step": 900000, "speed": 60})}}}})
    def stream(request: Request, mode: str = Query("replay", pattern="^(replay|worker)$"), well: int = Query(3, ge=1, le=25, examples=[3]),
               tags: str = Query("TP,CP", min_length=1, max_length=4096, examples=["TP,BT_HARD_DROP"]),
               speed: float = Query(60, ge=0.01, le=1_000_000, allow_inf_nan=False, examples=[60]),
               last_event_id: int | None = Header(None, alias="Last-Event-ID", ge=0)):
        """Replay at the chosen speed. Last-Event-ID resumes after that reading's timestamp."""
        if mode=="worker":
            return web.worker_stream(field, well, tags, last_event_id, folder(),
                                     stopping=getattr(request.app.state,"beta_stopping",None))
        return web.stream(field, well, tags, speed, last_event_id, folder())

    @router.get("/health", dependencies=only(), responses=example({"services": [
        {"name": "API", "status": "ok", "last_seen": 1796083200000, "lag_seconds": 0, "note": "Ready."}]}))
    def health():
        """Check whether the local services can answer. A draft has not been verified against its service."""
        return web.health(field, folder())

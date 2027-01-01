"""Small preview pictures and the local Mine pack. Only the checked expression language runs here."""
import ast
import json
from functools import lru_cache

import numpy as np
import pandas as pd
from fastapi import HTTPException

from calc.data import Field
from calc.engine import evaluate, parse, plain
from calc.functions import REGISTRY
from calc.values import CalcError


@lru_cache(maxsize=1)
def picture_source():
    # The hidden prefix gives even the month-long windows time to warm up.
    x = 200 + np.random.default_rng(4701).normal(0, .45, 3000)
    # One earlier recovery gives the drift comparison a baseline outside the visible picture.
    x[-312:-308] = np.linspace(197, 188, 4)
    x[-308:-288] = np.linspace(188.6, 200, 20)
    x[-90:-78] = np.linspace(198, 176, 12)
    x[-78:-48] = 176
    x[-48:-18] = np.linspace(176, 200, 30)
    frame = pd.DataFrame({"F7": x}, index=pd.date_range("2026-01-01", periods=len(x), freq="15min"))
    tags = {"POC": {"fields": [{"id":"F7", "dataType":"NUMBER", "title":"Tubing Pressure", "unit":"PSIG"}]}}
    devices = [{"id": i, "typeCode": t} for i,t in ((20001,"POC"),(10001,"MTR"),(30001,"CMP"))]
    return Field(devices, tags, lambda d: frame if d["id"] == 20001 else None), x[-120:].round(6).tolist()


def demo(code):
    field, x = picture_source()
    result, = evaluate(field, code, 1).outputs.values()
    return {"input": x, "output": plain(result)[-120:], "kind": result.kind}


def mine_entry(body):
    expr = body.formula.strip()
    try:
        tree = parse(expr)
        if len(tree.body) != 1 or not isinstance(tree.body[0], ast.Expr):
            raise CalcError("Write one expression using X, such as abs(X).")
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        forbidden = {"calc","group","tag","output","alarm","state","state_style","overlay_state"}
        if "X" not in names or names - {"X"} - (REGISTRY.keys() - forbidden):
            raise CalcError("Use X as the only stream and choose functions from the library.")
        unit = ", unit=" + json.dumps(body.unit) if body.unit else ""
        code = f"X = TP\nMINE_VALUE = (\n{expr}\n)\noutput({json.dumps(body.name)}, MINE_VALUE{unit})\n"
        picture = demo(code)
    except CalcError as exc:
        raise HTTPException(422, exc.as_dict()) from None
    except (ValueError, OverflowError, TypeError, ArithmeticError, RecursionError):
        raise HTTPException(422, "Check the numbers, windows and arguments in your formula.") from None
    return body.model_dump() | dict(code=code, demo=picture, library="Mine", one_stream=True, preload=None,
        code_card=None, functions=sorted(names-{"X"}), inputs=[], choices=["X"], equipment=["Any"],
        windows=[], limitations=[], version=1, category="Mine")


def mine(db, method="list", key=None, body=None):
    if key and not key.startswith("my-"):
        raise HTTPException(403, "Only formulas in Mine can be changed.")
    item = mine_entry(body) if body else None
    with db.open() as con:
        con.execute("CREATE TABLE IF NOT EXISTS my_formula (id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL)")
        if method == "list":
            return [json.loads(row["body"]) | {"id": f"my-{row['id']}"} for row in
                    con.execute("SELECT id, body FROM my_formula ORDER BY id")]
        if method == "create":
            number = con.execute("INSERT INTO my_formula(body) VALUES (:body)", {"body":json.dumps(item)}).lastrowid
            return item | {"id": f"my-{number}"}
        args = {"id":key[3:]}
        if not args["id"].isdigit() or not con.execute("SELECT 1 FROM my_formula WHERE id=:id", args).fetchone():
            raise HTTPException(404, "No saved formula with that id.")
        if method == "delete":
            con.execute("DELETE FROM my_formula WHERE id=:id", args)
            return {"deleted":key}
        con.execute("UPDATE my_formula SET body=:body WHERE id=:id", args | {"body": json.dumps(item)})
        return item | {"id":key}

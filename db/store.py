"""Read only the 18 checked-in questions. Values are bound by name, never put into SQL."""
from __future__ import annotations

import copy
import json
import math
import re
import sqlite3
import time
from contextlib import closing
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX_ROWS = 50_000
MAX_SECONDS = 5.0
GRID = 900_000
BIND = re.compile(r":([a-z_]+)\b")
BASE_FORMULAS = {f"B{i:02d}" for i in range(1, 12)}


class QueryError(ValueError):
    """A short explanation safe to display beside the question."""


@lru_cache(maxsize=1)
def _catalog():
    by_name = {}
    for item in json.loads((HERE / "queries.json").read_text(encoding="utf-8")):
        name = item["name"]
        if not re.fullmatch(r"Q[0-9]{2}", name) or name in by_name:
            raise RuntimeError("Invalid query catalog name")
        sql = (HERE / "queries" / f"{name}.sql").read_text(encoding="utf-8").strip()
        if set(BIND.findall(sql)) != set(item["parameters"]) or set(item["example"]) != set(item["parameters"]):
            raise RuntimeError(f"{name} has different parameters in its example and SQL")
        by_name[name] = dict(item, sql=sql)
    return by_name


def _check_parameters(item, params):
    required = item["parameters"]
    if not isinstance(params, dict) or set(params) != set(required):
        names = ", ".join(required) or "none"
        raise QueryError(f"Expected exactly these parameters for {item['name']} ({names}).")
    for name, kind in required.items():
        x = params[name]
        if kind == "well":
            ok = type(x) is int and 1 <= x <= 25
        elif kind == "tag":
            ok = isinstance(x, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,79}", x)
        elif kind == "formula":
            ok = isinstance(x, str) and re.fullmatch(r"B[0-9]{2}", x)
        elif kind == "number":
            ok = type(x) in (int, float) and 0 < x <= 1_000_000 and math.isfinite(x)
        elif kind == "hour_or_day":
            ok = type(x) is int and x in (3_600_000, 86_400_000)
        elif kind == "duration_ms":
            ok = type(x) is int and 0 <= x <= 120 * 86_400_000
        elif kind == "timestamp_ms":
            ok = type(x) is int and 0 <= x <= 253_402_300_799_999
        else:
            raise RuntimeError("Unknown catalog parameter type")
        if not ok:
            raise QueryError(f"Check {name}. An example value is {item['example'][name]}.")
    if "start" in params:
        if params["start"] >= params["end"]:
            raise QueryError("The end time must be after the start time.")
        if item["name"] in {"Q03", "Q07", "Q09", "Q10", "Q11", "Q15", "Q17"}:
            if params["start"] % GRID or params["end"] % GRID:
                raise QueryError("Choose start and end on the 15-minute grid, in milliseconds.")


def _draft_sql(backend, sql):
    """Translate only fixed SQL idioms and bind markers. Never substitute a parameter value."""
    month = "strftime('%Y-%m', m.close_ts / 1000, 'unixepoch')"
    if backend == "timescale":
        sql = sql.replace(month, "to_char(to_timestamp(m.close_ts / 1000.0) AT TIME ZONE 'UTC', 'YYYY-MM')")
        return BIND.sub(r"%(\1)s", sql)
    if backend == "duckdb":
        sql = sql.replace(month, "strftime(epoch_ms(m.close_ts), '%Y-%m')")
        return BIND.sub(r"$\1", sql)
    if backend == "oracle":
        sql = sql.replace(month, "TO_CHAR(DATE '1970-01-01' + m.close_ts / 86400000, 'YYYY-MM')")
        sql = sql.replace("WITH RECURSIVE", "WITH").replace("AS MATERIALIZED (", "AS (")
        sql = sql.replace("SELECT :start\n", "SELECT :start FROM dual\n")
        sql = sql.replace("SELECT :start - MOD(:start, 86400000)", "SELECT :start - MOD(:start, 86400000) FROM dual")
        sql = sql.replace("SELECT :start - 900000", "SELECT :start - 900000 FROM dual")
        sql = sql.replace("SELECT :end\n", "SELECT :end FROM dual\n")
        sql = re.sub(r"(\w+\.\w+) IS DISTINCT FROM (\w+\.\w+)", r"DECODE(\1, \2, 0, 1) = 1", sql)
        return BIND.sub(r":q_\1", sql)
    return sql


class Store:
    """SQLite is local. TimescaleDB, Oracle and DuckDB are draft readers for prepared databases."""

    def __init__(self, path: str | Path = "userdata/beta.db", backend: str = "sqlite"):
        if backend not in ("sqlite", "timescale", "oracle", "duckdb"):
            raise QueryError("Choose sqlite, timescale, oracle or duckdb.")
        self.path = path
        self.backend = backend
        self.draft = backend != "sqlite"

    @staticmethod
    def catalog():
        """Return a copy so editing a response cannot change what runs."""
        return copy.deepcopy(list(_catalog().values()))

    def _connect(self, timeout):
        if self.backend == "sqlite":
            uri = Path(self.path).resolve().as_uri() + "?mode=ro"
            db = sqlite3.connect(uri, uri=True, timeout=timeout)
            db.execute("PRAGMA query_only = ON")
            # Some Windows builds omit SQLite's optional math functions.
            db.create_function("mod", 2, lambda x, y: x % y, deterministic=True)
            return db
        if self.backend == "timescale":
            import psycopg
            db = psycopg.connect(str(self.path), connect_timeout=5, options="-c statement_timeout=5000")
            db.read_only = True
            return db
        if self.backend == "oracle":
            import oracledb
            db = oracledb.connect(str(self.path))
            db.call_timeout = max(1, int(timeout * 1000))
            db.cursor().execute("SET TRANSACTION READ ONLY")
            return db
        import duckdb
        return duckdb.connect(str(self.path), read_only=True)

    def _execute(self, db, sql, params):
        if self.backend == "oracle":
            params = {f"q_{k}": v for k, v in params.items()}
        cursor = db.cursor()
        cursor.execute(_draft_sql(self.backend, sql), params)
        return cursor

    def _check_data(self, db, params):
        if "well" in params:
            match = self._execute(db, "SELECT DISTINCT well FROM well_tag WHERE well = :well",
                                  {"well": params["well"]}).fetchone()
            if match is None:
                raise QueryError("This well is absent from the loaded data.")
        for key in ("tag", "other"):
            if key not in params:
                continue
            if "well" in params:
                found = self._execute(db, "SELECT tag_id FROM well_tag WHERE well = :well AND short_name = :tag",
                                      {"well": params["well"], "tag": params[key]}).fetchone()
            else:
                found = self._execute(db, "SELECT tag_id FROM tag WHERE short_name = :tag",
                                      {"tag": params[key]}).fetchone()
            if found is None:
                raise QueryError(f"No matching tag for {key}. Check its short name.")
        if "formula" in params and params["formula"] not in BASE_FORMULAS:
            found = self._execute(db, "SELECT formula_id FROM beta_extra WHERE formula_id = :formula",
                                  {"formula": params["formula"]}).fetchone()
            if found is None:
                raise QueryError("This Beta result is not in the loaded tables.")

    def query(self, name, params=None, *, limit=MAX_ROWS, timeout=MAX_SECONDS):
        """Run exactly one named question. Reject oversized output instead of presenting a partial table."""
        item = _catalog().get(name) if isinstance(name, str) else None
        if item is None:
            raise QueryError("Unknown question. Choose Q01 through Q18.")
        params = {} if params is None else params
        _check_parameters(item, params)
        if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
            raise QueryError("Choose a row limit between 1 and 50,000.")
        if type(timeout) not in (int, float) or not 0 < timeout <= MAX_SECONDS:
            raise QueryError("Choose a time limit of up to five seconds.")
        deadline = time.monotonic() + timeout
        try:
            with closing(self._connect(timeout)) as db:
                if self.backend == "sqlite":
                    db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
                self._check_data(db, params)
                result = self._execute(db, item["sql"], params)
                keys = [c[0].lower() for c in result.description]
                rows = []
                while batch := result.fetchmany(512):
                    if len(rows) + len(batch) > limit:
                        raise QueryError(f"More than {limit:,} rows. Choose a shorter period.")
                    rows.extend(dict(zip(keys, row)) for row in batch)
                    if time.monotonic() >= deadline:
                        raise QueryError("Time limit reached. Choose a shorter period.")
                return rows
        except QueryError:
            raise
        except ImportError as exc:
            raise QueryError(f"The optional driver for {self.backend} is missing.") from exc
        except sqlite3.Error as exc:
            if time.monotonic() >= deadline or str(exc) == "interrupted":
                raise QueryError("Time limit reached. Choose a shorter period.") from exc
            raise QueryError("Could not read the Beta tables. Check the database path and run the loader.") from exc
        except Exception as exc:
            if self.draft:
                raise QueryError(f"Check the draft {self.backend} connection and schema.") from exc
            raise

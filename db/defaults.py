"""Build SQL examples for one numeric stream after loading the synthetic data.

From the repository root, run python -m db.defaults --well 3 --stream TP.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from pathlib import Path
import sqlite3

import numpy as np

from calc.data import Field, WellData
from calc.engine import evaluate
from calc.templates import BINDINGS, catalog
from calc.values import CalcError, STEP

TABLE = """
CREATE TABLE IF NOT EXISTS default_value (
    well       INTEGER NOT NULL,
    tag_id     INTEGER NOT NULL,
    bar_type   TEXT    NOT NULL,
    close_ts   INTEGER NOT NULL,
    formula_id TEXT    NOT NULL,
    value      NUMERIC,
    PRIMARY KEY (well, tag_id, bar_type, formula_id, close_ts),
    FOREIGN KEY (tag_id, bar_type, close_ts)
        REFERENCES event_bar(tag_id, bar_type, close_ts) ON DELETE CASCADE
) WITHOUT ROWID
"""


def build_defaults(db: sqlite3.Connection, field: Field, well: int = 3, stream: str = "TP") -> int:
    """Save the 53 shipped one-stream results at their default settings. Return the row count."""
    data = WellData(field, well)
    if stream not in field.names or not stream.isidentifier():
        raise ValueError("Choose a loaded numeric tag such as TP or CP.")
    source = data.alias(stream)
    if source.kind != "num":
        raise ValueError("A Default SQL example needs a numeric tag.")
    device_type, field_id = field.names[stream].split(".")
    device = field.device_for(device_type, well)
    tag = db.execute("""SELECT tag_id FROM tag
                        WHERE device_id=:device AND field_id=:field AND short_name=:name AND kind='num'""",
                     {"device": device, "field": field_id, "name": stream}).fetchone()
    if not tag:
        raise ValueError("Load this stream first. Use the short tag name shown in the Workbench.")
    key = {"well": well, "tag": tag[0], "bar": "TIME_15M"}
    items = [t for t in catalog() if t["library"] == "Default" and t["one_stream"]]
    with db:
        db.execute(TABLE)
        # Rebuilding a bar should invalidate its 53 saved results without scanning the entire table.
        db.execute("CREATE INDEX IF NOT EXISTS ix_default_bar ON default_value(tag_id, bar_type, close_ts)")
        db.execute("DELETE FROM default_value WHERE well=:well AND tag_id=:tag AND bar_type=:bar", key)
        bars = db.execute("""SELECT close_ts, close FROM event_bar
                             WHERE tag_id=:tag AND bar_type=:bar ORDER BY close_ts""", key).fetchall()
        if not bars:
            raise ValueError("Load 15-minute bars for this stream first.")
        closes, readings = zip(*bars)
        grid = (data.times + STEP) * 1000
        positions = np.searchsorted(grid, closes)
        if (np.any(positions >= data.n) or not np.array_equal(grid[positions], closes)
                or not np.array_equal(source.data[positions], np.asarray(readings, dtype=float), equal_nan=True)):
            raise ValueError("The readings differ from the loaded bars. Reload the synthetic data first.")
        for item in items:
            # Run only the shipped checked language. Code cards themselves remain display text.
            code = item["code"].replace(BINDINGS["X"], f"X = {stream}", 1)
            result, = evaluate(field, code, well).outputs.values()
            rows = (key | {"close": stamp, "formula": item["id"], "value": result.at(int(pos))}
                    for stamp, pos in zip(closes, positions))
            db.executemany("""INSERT INTO default_value (well, tag_id, bar_type, close_ts, formula_id, value)
                              VALUES (:well, :tag, :bar, :close, :formula, :value)""", rows)
        refresh_defaults(db)
    return len(items) * len(bars)


def refresh_defaults(db: sqlite3.Connection) -> None:
    """Include the opt-in table when reporting row counts and space in Q18."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='default_value'").fetchone():
        return
    size = None
    try:
        row = db.execute("SELECT pgsize FROM dbstat WHERE aggregate=TRUE AND name='default_value'").fetchone()
        size = row[0] if row else None
    except sqlite3.OperationalError:
        pass  # Some SQLite builds omit the dbstat extension.
    db.execute("""INSERT OR REPLACE INTO table_stats(name, row_count, newest_ts, bytes)
                  SELECT 'default_value', COUNT(*), MAX(close_ts), :size FROM default_value""", {"size": size})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("userdata/beta.db"))
    parser.add_argument("--well", type=int, default=3)
    parser.add_argument("--stream", default="TP")
    args = parser.parse_args()
    if not args.db.is_file():
        parser.error("Start Beta once to build the database, then try again.")
    import app
    try:
        with closing(sqlite3.connect(args.db)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            count = build_defaults(db, app.field, args.well, args.stream)
    except (CalcError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))
    print(f"Saved {count:,} Default results for well {args.well}, {args.stream}.")


if __name__ == "__main__":
    main()

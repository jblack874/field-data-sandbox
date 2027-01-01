"""Loads data/ into the beta tables, then works out the beta results for every numeric tag.

    python -m db.load                     writes userdata/beta.db
    python -m db.load --tags TP,CP        only these tags, which is quicker

Safe to run again: the same data gives the same rows.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from calc.data import ALIASES, Field
from calc.functions import REGISTRY
from calc.values import STEP, Span, Val
from calc.beta_more import compute_extra, WELL_TAGS
from calc.beta import PLANNED, RUNNING, averages, status_words, steady

MODEL = "beta-1"
BAR = "TIME_15M"
PARAMS = {"fast": 6, "slow": 21, "smooth": 4, "window": "10h", "agility": 0.05, "restart": "4h", "rarity_window": "30d"}
SHORT = {target: name for name, target in ALIASES.items()}


def connect(path: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.execute("PRAGMA page_size=16384")
    db.executescript("PRAGMA journal_mode = WAL; PRAGMA foreign_keys = ON;")
    db.executescript("PRAGMA synchronous=NORMAL; PRAGMA cache_size=-98304; PRAGMA temp_store=FILE;")
    db.executescript(Path(__file__).with_name("schema_sqlite.sql").read_text(encoding="utf-8"))
    if "needs_attention" not in {r[1] for r in db.execute("PRAGMA table_info(signal_state)")}:
        db.close()
        raise RuntimeError("Old beta database. Keep a backup and choose a new --db path.")
    return db


def clean(a: np.ndarray) -> list[float | None]:
    return [None if v != v else float(v) for v in a.tolist()]


def beta_results(x: np.ndarray) -> dict[str, np.ndarray]:
    from types import SimpleNamespace
    Ctx = SimpleNamespace(n=len(x))

    def run(name: str, data: np.ndarray, **over: Any) -> np.ndarray:
        entry = REGISTRY[name]
        args = {p: d for p, _, d in entry.params if p != "x"} | over
        return entry.impl(Ctx, Val(data), **args).data

    # The two RSIs, band and delta all use the same two Wilder histories.
    def components(bars):
        u,d = averages(x, bars, 16)
        floor = np.maximum(1e-12, .001*(u+d))
        return 100*u/(u+d), .5*np.log(np.maximum(u,floor)/np.maximum(d,floor))
    fast,a=components(6)
    slow,b=components(21)
    band = steady(a-b, x, 4, 16)
    delta, speed = steady(fast-slow, x, 4, 16), run("kalman_speed", x)
    rare = run("rarity", band, window=Span("30d"))
    frozen = run("is_frozen", x)
    # False AND unknown is false. Otherwise an unknown input stays unknown.
    def both(a, b):
        return np.where((a == 0) | (b == 0), 0.0, a * b)

    fade = both(np.where(np.isnan(delta), np.nan, delta < 0), np.where(np.isnan(speed), np.nan, speed > 0))
    mask = both(np.where(np.isnan(rare), np.nan, rare >= 500), 1 - frozen)
    attention = REGISTRY["hold_for"].impl(Ctx, Val(mask, "bool"), Span("30m"), None).data
    return {"rsi_fast": fast, "rsi_slow": slow, "rolling_delta": delta,
            "resistance_band": band, "kalman_speed": speed, "move_size": run("move_size", x),
            "band_rarity": rare, "band_speed": band * (1 + np.abs(speed)), "fade_check": fade,
            "is_frozen": frozen, "needs_attention": attention}


def load(db: sqlite3.Connection, field: Field, only: set[str] | None = None) -> dict[str, int]:
    fresh = not db.execute("SELECT 1 FROM signal_state LIMIT 1").fetchone()
    if fresh:
        db.execute("DROP INDEX IF EXISTS ix_signal_rare")
    now = int(time.time() * 1000)
    db.execute("INSERT OR IGNORE INTO model_params VALUES (:ver, 'ALL', :params, 1, :now)",
               dict(ver=MODEL, params=json.dumps(PARAMS), now=now))
    counts = {"device": 0, "tag": 0, "raw_reading": 0, "event_bar": 0, "signal_state": 0}
    deferred, rarity = [], {}
    for device in field.devices.values():
        code, number = device["typeCode"], device["id"]
        db.execute("""INSERT INTO device VALUES (:id,:code,:name,:well,:cmp)
                      ON CONFLICT (device_id) DO UPDATE SET name = excluded.name""",
                   dict(id=number, code=code, name=device["name"], well=number % 10000 if code in ("POC","MTR") else None,
                        cmp=number if code == "CMP" else None))
        counts["device"] += 1
        frame = field.frame_for(device)
        for spot, spec in enumerate(s for (t, _), s in field.specs.items() if t == code):
            short = spec["id"] if code == "TST" else SHORT.get(f"{code}.{spec['id']}") or re.sub(r"[^A-Za-z0-9]", "", spec["title"])
            if only and short not in only:
                continue
            tag = number * 100 + spot
            kind = {"NUMBER": "num", "BOOLEAN": "bool"}.get(spec["dataType"], "cat")
            db.execute("""INSERT INTO tag VALUES (:id,:number,:field,:short,:title,:unit,:kind,:source,:step)
                          ON CONFLICT (tag_id) DO UPDATE SET title=excluded.title,unit=excluded.unit""",
                       dict(id=tag, number=number, field=spec["id"], short=short, title=spec["title"], unit=spec["unit"] or None,
                            kind=kind, source="beta_test" if code=="TST" else "field", step=STEP))
            counts["tag"] += 1
            if frame is None or not len(frame) or spec["id"] not in frame:
                continue
            # Replacing a source must also remove readings which have since become gaps.
            params = {"tag":tag}
            db.execute("DELETE FROM beta_wide WHERE tag_id=:tag AND bar_type='TIME_15M' AND model_ver='beta-1'", params)
            db.execute("DELETE FROM raw_reading WHERE tag_id=:tag", params)
            db.execute("DELETE FROM event_bar WHERE tag_id=:tag AND bar_type='TIME_15M'", params)
            db.execute("DELETE FROM signal_state WHERE tag_id=:tag AND bar_type='TIME_15M' AND model_ver='beta-1'", params)
            column = frame[spec["id"]].dropna()
            stamps = column.index.as_unit("ms").asi8
            db.executemany("""INSERT INTO raw_reading (tag_id,event_ts,arrival_ts,value_num,value_text)
                              VALUES (:id,:ts,:ts,:v,:txt)""",
                           (dict(id=tag, ts=t, v=None if kind=="cat" else float(v), txt=str(v) if kind=="cat" else None)
                            for t,v in zip(stamps.tolist(), column.tolist())))
            counts["raw_reading"] += len(column)
            if kind != "num":
                continue
            width = STEP * 1000
            ends = frame.index.as_unit("ms").asi8 // width
            consecutive = len(ends)==1 or np.all(np.diff(ends)==1)
            if consecutive and len(column) == len(ends):
                opens = (ends*width).tolist()
                # Use each indexed reading directly. This fast path has no gaps or repeated slots.
                db.execute("""INSERT INTO event_bar
                    (tag_id,bar_type,close_ts,bar_id,open_ts,open,high,low,close,mean,reading_count,missing_count)
                    SELECT tag_id,'TIME_15M',slot+900000,printf('%d:TIME_15M:%d',tag_id,slot),
                           slot,value_num,value_num,value_num,value_num,value_num,1,0
                    FROM (SELECT tag_id,event_ts / 900000 * 900000 AS slot,value_num
                          FROM raw_reading WHERE tag_id=:tag)""", params)
                bars = pd.DataFrame({"last": column.to_numpy(float)})
            elif consecutive:
                # One observation per slot. Copy the five identical values in SQLite.
                opens = (ends*width).tolist()
                values = frame[spec["id"]].to_numpy(dtype=float,na_value=np.nan)
                seen = np.isfinite(values).astype(int).tolist()
                ids = [f"{tag}:{BAR}:{o}" for o in opens]
                db.executemany("""INSERT INTO event_bar
                    (tag_id,bar_type,close_ts,bar_id,open_ts,open,high,low,close,mean,reading_count,missing_count)
                    VALUES (:id,'TIME_15M',:start+900000,:bar,:start,:v,:v,:v,:v,:v,:n,1-:n)""",
                    (dict(id=tag,start=t,bar=i,v=v,n=n) for t,i,v,n in zip(opens,ids,values.tolist(),seen)))
                bars = pd.DataFrame({"last":values})
            else:
                slots = pd.DataFrame({"slot": stamps // width, "v": column.to_numpy(float)}).groupby("slot")["v"]
                bars = slots.agg(["first","max","min","last","mean","count"]).reindex(range(ends[0],ends[-1]+1))
                opens = (bars.index.to_numpy() * width).tolist()
                ids = [f"{tag}:{BAR}:{o}" for o in opens]
                seen = bars["count"].fillna(0).astype(int).tolist()
                values = [clean(bars[c].to_numpy(float)) for c in ("first", "max", "min", "last", "mean")]
                db.executemany("""INSERT INTO event_bar (tag_id,bar_type,close_ts,bar_id,open_ts,open,high,low,close,mean,reading_count,missing_count)
                                  VALUES (:id,'TIME_15M',:end,:bar,:start,:o,:h,:l,:c,:m,:n,:missing)""",
                               (dict(id=tag,end=t+width,bar=i,start=t,o=o,h=h,l=l,c=c,m=m,n=n,missing=int(n==0))
                                for t,i,n,o,h,l,c,m in zip(opens,ids,seen,*values)))
            result = beta_results(bars["last"].to_numpy(float))
            def says(table):
                """True at each bar where the device's own status tag reads the given word. None when there is no such tag."""
                if code not in table or (code == "TST" and short != "BT_SHUT_IN"):
                    return None
                name, word = table[code]
                column = name if code == "TST" else ALIASES[name].split(".")[1]
                if column not in frame:
                    return None
                said = frame[column].dropna()
                said = said.groupby(said.index.as_unit("ms").asi8 // width).last()
                first = opens[0] // width
                return (said.reindex(range(first, first + len(bars))) == word).to_numpy(dtype=bool)
            planned, running = says(PLANNED), says(RUNNING)
            planned = np.zeros(len(bars), dtype=bool) if planned is None else planned
            status = status_words(bars["last"].tolist(), planned.tolist(), running=None if running is None else running.tolist())
            # Planned stops suppress alert output on the test tag. Field tags keep the raw evidence, and the status word says why.
            if short == "BT_SHUT_IN":
                result["needs_attention"][planned] = 0
            # Index the time-aligned vectors by grid position inside one read of the stored bars.
            fields = [result[name].tolist() for name in (
                "rsi_fast", "rsi_slow", "rolling_delta", "resistance_band", "kalman_speed",
                "move_size", "band_rarity", "band_speed", "fade_check", "is_frozen", "needs_attention")]
            fields.extend((status.tolist(), np.isfinite(result["kalman_speed"]).astype(int).tolist()))
            bind_columns(db, fields, opens[0], tag, """INSERT INTO signal_state
                (tag_id,bar_type,model_ver,close_ts,bar_id,rsi_fast,rsi_slow,rolling_delta,resistance_band,
                 kalman_speed,move_size,band_rarity,band_speed,fade_check,is_frozen,needs_attention,signal_status,warm)
                SELECT tag_id,bar_type,:ver,close_ts,bar_id,
                       beta_at(0,i), beta_at(1,i), beta_at(2,i), beta_at(3,i), beta_at(4,i),
                       beta_at(5,i), beta_at(6,i), beta_at(7,i), beta_at(8,i), beta_at(9,i),
                       beta_at(10,i), beta_at(11,i), beta_at(12,i)
                FROM (SELECT tag_id,bar_type,close_ts,bar_id,(open_ts - :start) / 900000 AS i
                      FROM event_bar WHERE tag_id=:tag AND bar_type='TIME_15M')""")
            data = bars["last"].to_numpy(float)
            if code!="TST":
                rarity[number,short] = (opens[0], result["band_rarity"])
            if short=="TP":
                deferred.append((tag,number,opens,data,result))
            else:
                write_extra(db, tag, opens, compute_extra({short:data},short,base=result))
            counts["event_bar"] += len(opens)
            counts["signal_state"] += len(opens)
    # Pair and well-wide results are stored on the tubing grid. Compare timestamps,
    # never row numbers, even when a neighbouring device started late.
    from calc.data import WellData
    for tag,number,opens,data,result in deferred:
        well = number-20000
        context = WellData(field,well)
        idx = (np.asarray(opens)//1000-context.start)//STEP
        def on_grid(values,positions):
            valid=(positions>=0)&(positions<len(values))
            aligned=np.full(len(data),np.nan)
            aligned[valid]=values[positions[valid]]
            return aligned
        peers={}
        for key in WELL_TAGS:
            code = ALIASES[key].split(".")[0]
            dev = field.device_for(code,well)
            if dev not in field.devices:
                continue
            if (dev,key) in rarity:
                start,values=rarity[dev,key]
                peers[key]=on_grid(values,(np.asarray(opens)-start)//(STEP*1000))
            else:
                values=on_grid(context.alias(key).data,idx)
                if np.isfinite(values).any():
                    peers[key]=beta_results(values)["band_rarity"]
        streams={"TP":data,"CP":on_grid(context.alias("CP").data,idx)}
        write_extra(db,tag,opens,compute_extra(streams,"TP",result,peers))
    if fresh:
        db.execute("PRAGMA threads=2")
        db.execute("CREATE INDEX IF NOT EXISTS ix_signal_rare ON signal_state (model_ver,bar_type,close_ts,band_rarity)")
    refresh_stats(db)
    from db.defaults import refresh_defaults
    refresh_defaults(db)
    db.commit()
    return counts


def write_extra(db,tag,opens,extra):
    empty = np.full(len(opens),np.nan)
    keys = ('B12','B13','B14','B15','B16','B17','B19','B20','B21','B22','B23','B24','B25','B26','B27','B28','B29','B30')
    fields = [extra.get(key, empty).tolist() for key in keys]
    bind_columns(db, fields, opens[0], tag, """INSERT INTO beta_wide
        (tag_id,bar_type,model_ver,close_ts,B12,B13,B14,B15,B16,B17,B19,B20,B21,B22,B23,B24,B25,B26,B27,B28,B29,B30)
        SELECT tag_id,bar_type,:ver,close_ts,
               beta_at(0,i), beta_at(1,i), beta_at(2,i), beta_at(3,i), beta_at(4,i), beta_at(5,i),
               beta_at(6,i), beta_at(7,i), beta_at(8,i), beta_at(9,i), beta_at(10,i), beta_at(11,i),
               beta_at(12,i), beta_at(13,i), beta_at(14,i), beta_at(15,i), beta_at(16,i), beta_at(17,i)
        FROM (SELECT tag_id,bar_type,close_ts,(open_ts - :start) / 900000 AS i
              FROM event_bar WHERE tag_id=:tag AND bar_type='TIME_15M')""")


def bind_columns(db, fields, start, tag, sql):
    """Read computed values by column and slot, avoiding a Python dictionary per row."""
    db.create_function("beta_at", 2, lambda column, slot: fields[column][slot])
    try:
        db.execute(sql, {"ver": MODEL, "start": start, "tag": tag})
    finally:
        db.create_function("beta_at", 2, None)


def refresh_stats(db):
    # Use a snapshot so opening the catalog never scans millions of rows.
    stats = db.execute("""
        SELECT 'device',COUNT(*),NULL FROM device UNION ALL
        SELECT 'tag',COUNT(*),NULL FROM tag UNION ALL
        SELECT 'raw_reading',COUNT(*),MAX(event_ts) FROM raw_reading UNION ALL
        SELECT 'event_bar',COUNT(*),MAX(close_ts) FROM event_bar UNION ALL
        SELECT 'signal_state',COUNT(*),MAX(close_ts) FROM signal_state UNION ALL
        SELECT 'model_params',COUNT(*),MAX(created_ts) FROM model_params UNION ALL
        SELECT 'checkpoint',COUNT(*),MAX(saved_ts) FROM checkpoint UNION ALL
        SELECT 'alarm_event',COUNT(*),MAX(opened_ts) FROM alarm_event UNION ALL
        SELECT 'beta_wide',COUNT(*),MAX(close_ts) FROM beta_wide UNION ALL
        SELECT 'beta_ids',COUNT(*),NULL FROM beta_ids
    """).fetchall()
    try:
        sizes = dict(db.execute("SELECT name, pgsize FROM dbstat WHERE aggregate=TRUE"))
    except sqlite3.OperationalError:
        sizes = {}  # SQLite builds without DBSTAT can still show counts and times.
    db.executemany("INSERT OR REPLACE INTO table_stats VALUES (:name,:n,:ts,:size)",
                   (dict(name=k,n=n,ts=t,size=sizes.get(k)) for k,n,t in stats))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="userdata/beta.db")
    ap.add_argument("--tags", help="short names, such as TP,CP")
    options = ap.parse_args()
    import app
    Path(options.db).parent.mkdir(exist_ok=True)
    began = time.perf_counter()
    made = load(connect(options.db), app.field, set(options.tags.split(",")) if options.tags else None)
    print(", ".join(f"{k} {v:,}" for k, v in made.items()), f"in {time.perf_counter() - began:.0f} s")

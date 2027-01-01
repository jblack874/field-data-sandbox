"""Time a clean load in a private temporary folder. No field file is read or changed."""
import argparse
from functools import lru_cache
from pathlib import Path
import tempfile
from time import perf_counter

import numpy as np
import pandas as pd

from calc.data import Field
from calc.testbench import attach
from db.load import connect, load
from db.store import Store


def fixture(days):
    import app
    times = pd.date_range("2026-12-01",periods=days*96,freq="15min")
    @lru_cache(maxsize=55)
    def frame(key):
        dev = next(d for d in app.DEVICES if d["id"]==key)
        fields = app.TAGS[dev["typeCode"]]["fields"]
        out = {}
        rng = np.random.default_rng(key)
        for f in fields:
            if f["dataType"]=="NUMBER":
                out[f["id"]]=float(f["sample"])*(1+np.sin(np.arange(len(times))*np.pi/48)*.01+rng.normal(0,.006,len(times)))
            else:
                out[f["id"]]=(f["sample"]=="true") if f["dataType"]=="BOOLEAN" else f["sample"]
        return pd.DataFrame(out,index=times)
    return attach(Field(app.DEVICES,app.TAGS,lambda d:frame(d["id"])))


def measure(days,path):
    field=fixture(days)
    started=perf_counter()
    con=connect(path)
    counts=load(con,field)
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    elapsed=perf_counter()-started
    print(f"## {days} days\n\n{elapsed:.2f} seconds to load, {path.stat().st_size/1e6:.2f} MB. {counts['raw_reading']:,} stored readings including the bench.\n", flush=True)
    import gc
    gc.collect()  # discard temporary loader objects before timing the reader
    print("| Query | Rows | Slowest of 3, ms | Target, ms | Result |\n|---|---:|---:|---:|---|")
    store=Store(path)
    results=[]
    for item in store.catalog():
        name=item["name"]
        params=item["example"]
        limit=300 if name in {"Q04","Q05","Q08","Q13","Q14","Q17","Q18"} else 50
        measures=[]
        for _ in range(3):
            tick=perf_counter()
            rows=store.query(name,params)
            measures.append((perf_counter()-tick)*1000)
        if name=="Q17":
            assert not rows, rows[:1]
        largest=max(measures)
        results.append((largest,item))
        print(f"| {name} | {len(rows)} | {largest:.2f} | {limit} | {'Pass' if largest < limit else 'Slow'} |",flush=True)
    for _,item in sorted(results,key=lambda t:-t[0])[:3]:
        print("\n###",item["name"],"\n\n```")
        # The plan is for the immutable catalog file, never text from the caller.
        plan = Path(__file__).with_name("plans") / (item["name"]+".sql")
        for row in con.execute(plan.read_text(encoding="utf-8"),item["example"]):
            print(row[3])
        print("```")
    audit=next(t for t in store.catalog() if t["name"]=="Q17")
    params=audit["example"].copy()
    params["end"]=params["start"]+days*86400000
    tick=perf_counter()
    assert con.execute(audit["sql"],params).fetchone() is None
    print(f"\nFull Q17 offline audit of {days} days found zero differences in {perf_counter()-tick:.2f} seconds.",flush=True)
    con.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days",type=int,choices=[7,90],nargs="+",default=[7,90])
    args=parser.parse_args()
    for days in args.days:
        with tempfile.TemporaryDirectory() as temp:
            measure(days,Path(temp)/"test.db")

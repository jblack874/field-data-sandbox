"""Public, deterministic test shapes. Event ends are exclusive UTC milliseconds."""
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from calc.values import STEP

CONFIG = json.loads((Path(__file__).parents[1]/"config/testbench.json").read_text(encoding="utf-8"))
TAGS = CONFIG["tags"]
DEVICE = {k: CONFIG[k] for k in ("id","name","typeCode")}
FIELDS = [dict(id=key, title=key, dataType="STRING" if key=="BT_STATUS" else "NUMBER",
               unit="" if key=="BT_STATUS" else "MCF/D" if key=="BT_SLUG_Q" else "PSIG") for key in TAGS]
PER_CP, PER_Q, FAULT = .8, -.05, -12  # the answers a partial derivative should find on the slugging well


def slugging(count, seed):
    """Casing pressure and flow rate that rise and fall together by the slug, plus a slow wander of their own."""
    rng = np.random.default_rng(seed)
    cycle = np.zeros(count)
    t = 0
    while t < count:
        n = max(4,int(rng.normal(14,3)))
        up = max(1,int(n*.7))
        wave = np.r_[np.linspace(-1,1,up),np.linspace(1,-1,n-up)]*rng.uniform(.6,1.3)
        cycle[t:t+n] = wave[:count-t]
        t += n
    def wander(size):
        out = np.zeros(count)
        for i,e in enumerate(rng.normal(0,size,count)):
            out[i] = .96*(out[i-1] if i else 0)+e
        return out
    return 120+12*cycle+wander(1.2), 300-25*cycle+wander(6), rng.normal(0,.3,count)


@lru_cache(maxsize=6)
def build(start, count, seed=CONFIG["seed"]):
    times = pd.date_range(pd.Timestamp(start,unit="ms"), periods=count, freq="15min")
    columns, events = {}, {}
    at = min(int(count * .6), max(0, count-290))
    width = STEP*1000
    for i,(name,shape) in enumerate(TAGS.items()):
        rng = np.random.default_rng(seed+i)
        # Independent noise with sigma 1/sqrt(2) gives one psi RMS per change.
        x = 200 + rng.normal(0, 2**-.5, count)
        spans = []
        def mark(t, n, label=shape):
            end = min(count, t+n)
            if t < end:
                spans.append(dict(start=int(start+t*width), end=int(start+end*width), label=label))
            return slice(t,end)
        def ramp(t,n,base,step):
            span = mark(t,n)
            x[span] = base + np.arange(1,len(x[span])+1)*step
        if name == "BT_STEADY":
            mark(0,count)
        elif name == "BT_SLOW_SLIDE":
            n = 3*96
            ramp(at,n,200,-.15)
            x[at+n:] -= n*.15
        elif name in ("BT_HARD_DROP","BT_DOUBLE_DOWN","BT_V_SNAP"):
            base = x[at-1] if at else 200
            ramp(at,12,base,-2)
            if name == "BT_HARD_DROP":
                x[at+12:] -= 24
            elif name == "BT_V_SNAP":
                ramp(at+12,12,base-24,2)
            else:
                x[mark(at+12,6)] = base-24
                ramp(at+18,12,base-24,-2)
                x[at+30:] -= 48
        elif name == "BT_STAIRS":
            for j in range(5):
                x[mark(at+12*j,12)] = 200-3*(j+1)
            x[at+60:] -= 15
        elif name == "BT_SPIKE":
            x[mark(at,1)] = (x[at-1] if at else 200)+8
        elif name == "BT_BURSTS":
            for t in range(0,count,96):
                loud = (t//96)%2
                span = mark(t,96,"Loud" if loud else "Quiet")
                x[span] = 200 + (x[span]-200)*(3 if loud else .35)
        elif name == "BT_SNAP_FASTER":
            for t in range(60,count,96):
                span = 20 if t<count//2 else 6
                base = x[t-1]
                ramp(t,4,base,-3)
                ramp(t+4,span,base-12,12/span)
        elif name == "BT_FROZEN":
            x[mark(at,32)] = x[at-1] if at else 200
        elif name == "BT_GAPS":
            x[rng.random(count)<.03] = np.nan
            for t in [at,at+72]:
                x[t:t+2] = np.nan
            edges = np.flatnonzero(np.diff(np.r_[False,np.isnan(x),False]))
            for a,b in edges.reshape((-1,2)):
                mark(int(a),int(b-a))
        elif name == "BT_LOST":
            x[mark(at,48)] = np.nan
        elif name == "BT_SHUT_IN":
            ramp(at,48,200,.5)
        elif name == "BT_STATUS":
            x = np.full(count,"RUNNING",dtype=object)
            x[mark(at,48)] = "SHUT IN"
        elif name.startswith("BT_SLUG"):
            casing,rate,noise = slugging(count,seed+1000)
            if name == "BT_SLUG_TP":
                x = 200+PER_CP*(casing-120)+PER_Q*(rate-300)+noise
                x[mark(at,48)] += FAULT
            else:
                x = casing if name == "BT_SLUG_CP" else rate
                mark(0,count)
        columns[name]=x
        events[name]=dict(name=name,shape=shape,events=spans,kind="cat" if name=="BT_STATUS" else "num")
    return pd.DataFrame(columns,index=times), dict(device=DEVICE,start=start,step=width,count=count,tags=list(events.values()))


def attach(field):
    """Attach only to the calculation field. Keep the original device API unchanged."""
    original = field.frame_for
    field.devices[90001] = DEVICE
    field.tags = field.tags | {"TST":{"fields":FIELDS}}
    for f in FIELDS:
        field.specs["TST",f["id"]] = f
        field.names[f["id"]] = "TST."+f["id"]
    def bench():
        # A missing device may leave the rest of the field usable.
        for d in field.devices.values():
            if d["typeCode"]!="TST":
                frame=original(d)
                if frame is not None and len(frame):
                    ticks=frame.index.as_unit("s").asi8//STEP
                    return build(int(ticks[0])*STEP*1000,int(ticks[-1]-ticks[0])+1)
        return build(0,0)
    field.bench=bench
    field.frame_for=lambda d: bench()[0] if d["typeCode"]=="TST" else original(d)
    return field

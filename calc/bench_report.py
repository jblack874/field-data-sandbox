"""Rebuild the public experiment with python -m calc.bench_report."""
from pathlib import Path

import numpy as np

from calc.testbench import build
from db.load import beta_results
from calc.beta_more import compute_extra
from calc.comparison import compare,rank

N = 40*96
START = 1780272000000
BASE = dict(zip(("B%02d"%i for i in range(1,12)), (
    "rsi_fast","rsi_slow","rolling_delta","resistance_band","kalman_speed","band_speed","move_size",
    "band_rarity","fade_check","is_frozen","needs_attention")))
# A probe is a reproducible visual threshold, never a field operating limit.
PROBES = {
 "B01":("RSI below 30",lambda v:v<30), "B02":("RSI below 40",lambda v:v<40),
 "B03":("delta below −8",lambda v:v < -8), "B04":("band below −0.3",lambda v:v < -.3),
 "B05":("speed below −0.5",lambda v:v < -.5), "B06":("product below −0.5",lambda v:v < -.5),
 "B07":("move outside ±3",lambda v:abs(v)>=3),"B08":("rarity ≥500",lambda v:v>=500),
 "B09":("fade is true",lambda v:v==1),"B10":("frozen is true",lambda v:v==1),
 "B11":("attention is true",lambda v:v==1)
}


PROBES.update({
 "B12":("absolute gap ≥2",lambda v:abs(v)>=2), "B13":("at least half back",lambda v:v>=.5),
 "B14":("half time recorded",lambda v:v>0), "B15":("extra fall ≥25%",lambda v:v>=.25),
 "B16":("median time ratio below 0.8",lambda v:v<.8),
 "B17":("histogram below −0.25",lambda v:v<-.25), "B19":("position below 10",lambda v:v<10),
 "B20":("efficiency above 0.7",lambda v:v>.7), "B21":("downward sum reached 5",lambda v:v>=5),
 "B22":("upward sum reached 5",lambda v:v>=5), "B23":("slope below −0.4",lambda v:v<-.4),
 "B24":("score below −30",lambda v:v< -30), "B25":("position below −1",lambda v:v< -1),
 "B26":("new extreme",lambda v:v==1), "B27":("short noise twice long",lambda v:v>2),
 "B28":("absolute divergence ≥8",lambda v:abs(v)>=8), "B29":("at least one rare stream",lambda v:v>=1),
 "B30":("surprise above 2",lambda v:v>2), "B31":("distance outside ±3",lambda v:abs(v)>=3),
 "B32":("delta below −20",lambda v:v<-20), "B33":("alarm is true",lambda v:v==1),
 "B34":("position below 30",lambda v:v<30), "B35":("room above 5",lambda v:v>5),
 "B36":("partial outside ±0.5",lambda v:abs(v)>=.5), "B37":("explained above 50",lambda v:v>50),
 "B38":("leftover below −3",lambda v:v<-3)
})


def results(frame, name):
    base = beta_results(frame[name].to_numpy())
    peer=frame["BT_BURSTS" if name=="BT_STEADY" else "BT_STEADY"].to_numpy().copy()
    peer[frame[name].isna()] = np.nan
    extra=compute_extra({"TP":frame[name].to_numpy(),"CP":peer},"TP",base)
    return {id:base[col] for id,col in BASE.items()}|extra


def make():
    frame, meta = build(START,N)
    rows, failures, fades = [], {}, []
    for tag in meta["tags"]:
        name = tag["name"]
        if name=="BT_STATUS":
            for key in PROBES:
                rows.append(f"| {key} | {name} | Text input | Correct rejection | — |")
            continue
        scores = results(frame,name)
        a = (tag["events"][0]["start"]-START)//900000
        b = (tag["events"][-1]["end"]-START)//900000
        if name=="BT_SNAP_FASTER":
            a = N//2
        for key, (label, probe) in PROBES.items():
            y=scores[key]
            start,end=a,b
            if key in ("B09","B13","B14") and name=="BT_V_SNAP":
                start+=12
            window=y[start:end]
            hits=np.flatnonzero(probe(window)&np.isfinite(window))
            valid=window[np.isfinite(window)]
            desc=f"{len(hits)} hits"
            if len(valid):
                desc+=f", range {valid.min():.3g} to {valid.max():.3g}"
            else:
                desc="No value"
            target = None
            if name in ("BT_STEADY","BT_SHUT_IN","BT_SPIKE") and key in ("B10","B11","B33"):
                target=False
            elif name=="BT_FROZEN" and key=="B10":
                target=True
            elif name=="BT_SNAP_FASTER" and key=="B16":
                target=True
            elif name=="BT_V_SNAP" and key in ("B09","B13","B14"):
                target=True
            elif name=="BT_DOUBLE_DOWN" and key=="B15":
                target=True
            elif name=="BT_SPIKE" and key=="B07":
                target=True
            elif name in ("BT_HARD_DROP","BT_SLOW_SLIDE","BT_STAIRS","BT_DOUBLE_DOWN") and key in (
                    "B01","B02","B03","B04","B05","B06","B07","B08","B11","B17","B19","B20","B21","B23","B24","B25","B26","B30","B31","B32","B33","B34","B38"):
                target=True
            verdict="Context only"
            delay=str(int(hits[0])) if len(hits) else "—"
            if target is not None:
                passed=bool(len(hits))==target and bool(len(valid))
                verdict="Pass" if passed else "Miss" if target else "Unwanted flag"
                if not passed:
                    failures.setdefault(key,[]).append(name)
            if name in ("BT_LOST","BT_GAPS"):
                gaps=frame[name].isna().to_numpy()
                bad=int(np.isfinite(y[gaps]).sum())
                desc=f"{bad} values in {gaps.sum()} missing slots"
                verdict="Pass" if not bad else "Gap leak"
                if bad:
                    failures.setdefault(key,[]).append(name)
                delay="—"
            if name=="BT_HARD_DROP" and key in ("B03","B04","B06"):
                fades.append(f"{key} reached {min(window):.4f} and finished at {window[-1]:.4f}.")
            rows.append(f"| {key} | {name} | {desc} | {verdict} | {delay} |")
    lines=["# Beta shape checks", "", "Recreate with `python -m calc.bench_report`. The same seed drives 40 days of quarter-hour synthetic signals. "
           "One step is the expected RMS change in the quiet reference signal. The benchmark includes background noise.",
           "", "Delay counts readings from the start of the public event to the first probe hit, including zero. "
           "For V recovery use the turn, for faster recoveries use the midpoint. A dash means no hit or no timing test. "
           "Context only means this shape has no pass target for this measure. A hit is a reading, not an alarm episode.",
           "", "Directional probes should react to the slide, falls and stairs. The turn, extra decline, faster recovery, freeze and spike have separate probes. "
           "Frozen and attention should stay quiet on steady readings, spikes and planned stops. Planned stops are additionally suppressed at the service. "
           "The gap test requires missing output at every missing input. These are visual checks, never detection scores.",
           "", " ".join(fades),"","## Probes",""]
    lines += [f"- {k} uses {v[0]}." for k,v in PROBES.items()]
    lines+=["","B28 and B29 use each pressure tag with the steady tag as the second stream. For steady itself, the second stream is bursts. Both streams are absent in the gap test.",""]+rank(rows, failures, PROBES)+[""]+compare(PROBES,BASE)
    lines+=["","## Where to be careful",""]+[f"- {k} missed the target on {', '.join(v)}." for k,v in sorted(failures.items())]
    lines+=["","## Full results","","| Formula | Signal | Observed | Check | Delay |","|---|---|---|---|---:|"]+rows
    return "\n".join(lines)+"\n",failures


if __name__=="__main__":
    report, failures = make()
    (Path(__file__).parents[1]/"docs/BETA_RESULTS.md").write_text(report,encoding="utf-8")
    print(failures)

"""Compare 37 outputs with one another, using only reproducible synthetic measurements."""
from pathlib import Path
import json
import numpy as np
import pandas as pd

from calc.beta_more import compute_extra, WELL_TAGS, _indicator
from calc.data import WellData
from db.benchmark import fixture
from db.load import beta_results


def compare(probes, base_keys):
    # Pool time-aligned tubing observations on all 25 wells. Add public reference
    # perturbations so recovery-based features have completed examples.
    field = fixture(40)
    samples=[]
    for well in field.wells():
        data=WellData(field,well)
        streams={k:data.alias(k).data.copy() for k in WELL_TAGS}
        x=streams["TP"]
        unit=np.std(np.diff(x))
        for i in range(64, len(x)-30, 96):
            scale=unit*(6+(well+i//96)%9)
            duration=6+(well+i//96)%15
            x[i:i+5]-=np.linspace(0,scale,5)
            x[i+5:i+5+duration]-=np.linspace(scale,0,duration)
        base=beta_results(x)
        extra=compute_extra(streams,"TP",base)
        samples.append(pd.DataFrame({k:base[n] for k,n in base_keys.items()}|extra))
    all_values=pd.concat(samples,ignore_index=True)
    order=list(probes)
    matrix=all_values[order].corr(min_periods=100)
    root=Path(__file__).parents[1]/"docs"
    matrix.to_csv(root/"BETA_CORRELATIONS.csv",float_format="%.8f",lineterminator="\n")
    pairs=[]
    for i,key in enumerate(order):
        for other in order[i+1:]:
            r=matrix.loc[key,other]
            if abs(r)>.95:
                n=len(all_values[[key,other]].dropna())
                pairs.append(f"- {key} and {other} have r = {r:.4f} across {n:,} paired readings.")
    return ["## Overlap across wells","",
        "The matrix in BETA_CORRELATIONS.csv uses 40 days on each of 25 synthetic wells. Daily falls of different sizes and recovery times were added to tubing pressure to exercise recovery measures. "
        "The other 21 streams per well supply the comparison and breadth background. Pearson correlations use paired finite readings. "
        "True and false count as 1 and 0. A blank means constant or fewer than 100 paired readings. The cutoff is absolute r above 0.95. "
        "Joe's reserved B18 has no implementation or comparison.",""]+(pairs or ["No pair crossed that cutoff."])


def rank(rows, failures, probes):
    # A task-driven operator order, not an estimate of accuracy. List the risks alongside it.
    groups=[
       ("Check data first",["B10","B27"],"A flat or newly noisy source changes how much to trust the rest."),
       ("Understand the direction",["B04","B05","B03","B07","B23","B24","B20"],"Read the band and speed together. Use a slope or rank trend to check the direction over more than one reading."),
       ("Review a turn",["B13","B14","B16","B15","B09"],"Recovery share and elapsed time describe different parts of one event. Drift needs repeated completed recoveries."),
       ("Prioritize a field review",["B33","B31","B08","B11","B28","B29","B30"],"Attention Alarm is the rule in use, and B11 is the older one. Check the planned status before using attention. Surprise is exactly the log of rarity and adds no independent evidence."),
       ("Compare two streams",["B36","B37","B38"],"Read How Much Is Explained first. A partial and a leftover only mean something when it is high."),
       ("Inspect alternatives",["B01","B02","B34","B35","B32","B06","B12","B17","B19","B21","B22","B25","B26"],"Fast and slow RSI underpin both delta and band. The product amplifies band, and both cumulative sums depend on move size.")]
    assert {k for _,ids,_ in groups for k in ids}==set(probes)
    lines=["## Suggested order for a first review","","This order reflects the shape checks and the task each measure serves. It is not a ranking of field performance.",""]
    for title,keys,why in groups:
        misses=[k for k in keys if k in failures]
        lines.append(f"- **{title}** — {', '.join(keys)}. {why}"+(f" Review the missed checks for {', '.join(misses)} below." if misses else ""))
    return lines

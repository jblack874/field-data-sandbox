"""Compare the two gap policies on loaded synthetic tubing pressure for all 25 wells."""
from calc.engine import evaluate
import numpy as np
import app


def check():
    counts={"pause":0,"restart":0}
    changed=0
    for well in app.field.wells():
        histories=[]
        for policy in counts:
            source=f'''H = hysteresis(TP,enter=200,clear=197,enter_for="30m",clear_for="30m",gaps="{policy}")
P = hold_for(TP > 200,"30m",gaps="{policy}")
output("H",H)
output("P",P)'''
            results=evaluate(app.field,source,well)
            intervals=[]
            for name,out in results.outputs.items():
                begin=None
                for i,v in enumerate(out.data):
                    if v==1 and begin is None:
                        begin=i
                    if v==0 and begin is not None:
                        intervals.append((name,begin,i))
                        begin=None
                if begin is not None:
                    intervals.append((name,begin,None))
            counts[policy]+=len(intervals)
            histories.append(set(intervals))
        changed+=len(histories[0]^histories[1])
    print("Periods per policy",counts,"Unmatched periods in either direction",changed)


if __name__=="__main__":
    check()

"""Exercise the real loopback server. Start it in a separate terminal first."""
from __future__ import annotations

import argparse
import json
import time

from start_beta import HOST, login


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8001)
    args=parser.parse_args()
    base=f"http://{HOST}:{args.port}"
    errors=[]
    try:
        client=login(base)
    except Exception:
        print("FAIL sign in. Check the port and local demo settings.")
        return 1
    print("PASS sign in",flush=True)
    def request(path,body=None,**kw):
        r=client.request("POST" if body is not None else "GET",base+"/sandbox/"+path,json=body,timeout=15,**kw)
        result=r.json()
        if r.status_code!=200 or result.get("ok") is False:
            raise ValueError(str(result.get("errors",result.get("detail","Failed call")))[:200])
        return result
    def run(name,fn):
        try:
            text=fn()
            print("PASS",name,text or "",flush=True)
        except Exception as exc:
            print("FAIL",name,str(exc)[:240],flush=True)
            errors.append(name)
    def formula(t):
        if t["one_stream"]:
            result=request("formulas/"+t["id"]+"/apply",dict(stream="TP",well=3,params={}))
        else:
            result=request("calculations/preview",dict(source=t["code"],well=3,params={}))
        values=result["outputs"][0]["values"]
        if not values or len(values)!=result["count"]:
            raise ValueError("No result slots")
        n=sum(v is not None for v in values)
        return f"{n}/{len(values)} readings"+(" (waiting for history or an event)" if not n else "")
    def question(q):
        r=request("queries/"+q["name"],q["example"])
        if q["name"]=="Q17" and r["count"]:
            raise ValueError(f"{r['count']} bars differ")
        return f"{r['count']} rows"
    def feed():
        end=time.monotonic()+30
        readings=0
        last=None
        with client.get(base+"/sandbox/stream",params={"mode":"worker","well":3,"tags":"TP,CP,BT_STEADY"},
                        timeout=35,stream=True) as response:
            response.raise_for_status()
            for raw in response.iter_lines(chunk_size=1):
                if raw.startswith(b"id: "):
                    stamp=int(raw[4:])
                    if last is not None and stamp<=last:
                        raise ValueError("Duplicate or out-of-order reading")
                    last=stamp
                elif raw.startswith(b"data: ") and "values" in json.loads(raw[6:]):
                    readings+=1
                if time.monotonic()>=end:
                    break
        if not readings or time.monotonic()<end:
            raise ValueError("The live worker did not keep sending samples.")
        return f"{readings} updates in at least 30 seconds"
    with client:
        templates=[t for t in request("formulas")["formulas"] if t["library"]=="Beta"]
        queries=request("queries")["queries"]
        if len(templates)!=29 or len(queries)!=18:
            print("FAIL catalog count",len(templates),len(queries))
            errors.append("catalog")
        for t in templates:
            run(t["id"],lambda:formula(t))
        for q in queries:
            run(q["name"],lambda:question(q))
        run("live feed",feed)
    return int(bool(errors))


if __name__=="__main__":
    raise SystemExit(main())

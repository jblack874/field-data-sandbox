"""Watch a local, synthetic run and leave an hourly or final report. No device writes."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, ExitStack
import csv
import ctypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time

from start_beta import ROOT, check, login, prepare, reserve, serve

MEMORY_LIMIT_BYTES=3_000_000_000

QUICK=[
    ("hard_drop", 15, 135, "BT_HARD_DROP", "LOW"),
    ("v_snap", 120, 150, "BT_V_SNAP", "LOW"),
    ("frozen", 260, 80, "BT_FROZEN", "FROZEN"),
    ("lost", 360, 60, "BT_LOST", "NO_SIGNAL"),
    ("shut_in", 470, 80, "BT_SHUT_IN", "EXPECTED_DOWN"),
]


@contextmanager
def awake():
    """ES_CONTINUOUS and ES_SYSTEM_REQUIRED apply only to this calling thread."""
    if sys.platform!="win32":
        yield "Non-Windows test host. Sleep prevention not exercised."
        return
    set_state=ctypes.windll.kernel32.SetThreadExecutionState
    set_state.argtypes=[ctypes.c_uint32]
    set_state.restype=ctypes.c_uint32
    previous=set_state(0x80000001)
    if not previous:
        raise RuntimeError("Windows could not keep this session awake.")
    try:
        yield "Windows sleep prevention requested for this run only."
    finally:
        if not set_state(previous|0x80000000):
            print("Windows could not restore the previous thread sleep request.")


class WindowsCounters(ctypes.Structure):
    """PROCESS_MEMORY_COUNTERS_EX. SIZE_T is pointer-sized on Windows ARM64."""
    _fields_=[("cb",ctypes.c_uint32),("faults",ctypes.c_uint32)]+[
        (key,ctypes.c_size_t) for key in
        ("peak","rss","peak_paged","paged","peak_nonpaged","nonpaged","page","peakpage","private")]


def windows_memory(api):
    # Never infer this handle from a launcher's PID or walk unrelated Python processes.
    current=api.kernel32.GetCurrentProcess
    current.argtypes=[]
    current.restype=ctypes.c_void_p
    fn=api.psapi.GetProcessMemoryInfo
    fn.argtypes=[ctypes.c_void_p,ctypes.POINTER(WindowsCounters),ctypes.c_uint32]
    fn.restype=ctypes.c_int
    c=WindowsCounters()
    c.cb=ctypes.sizeof(c)
    if not fn(current(),ctypes.byref(c),c.cb) or not c.rss or not c.private:
        raise RuntimeError(f"Cannot measure memory in Python PID {os.getpid()}. Stopping.")
    # The working set and private committed memory overlap. Never add them.
    return max(c.rss,c.private)


def memory():
    if sys.platform=="win32":
        return windows_memory(ctypes.windll)
    if Path("/proc/self/statm").exists():
        return int(Path("/proc/self/statm").read_text().split()[1])*os.sysconf("SC_PAGE_SIZE")
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=="darwin" else 1024)


def guard(folder,run=None):
    if shutil.disk_usage(folder).free<5_000_000_000:
        raise RuntimeError("Less than 5 GB of disk space remains.")
    used=memory()
    if used<=0:
        raise RuntimeError("Cannot measure process memory. Stopping.")
    if run is not None:
        run["peak_bytes"]=max(run.get("peak_bytes",0),used)
    if used>MEMORY_LIMIT_BYTES:
        raise RuntimeError(f"Memory stop for Python PID {os.getpid()}. Measured {used:,} bytes "
                           f"above {MEMORY_LIMIT_BYTES/1e9:g} GB ({MEMORY_LIMIT_BYTES:,} bytes).")
    return used


def bind_roles(run,server):
    """The Worker is called directly here. The server must be in this same interpreter."""
    worker_pid=os.getpid()
    web_pid=server.process_id
    if not server.is_alive() or web_pid!=worker_pid:
        raise RuntimeError("Cannot confirm the web server shares the monitored worker process. Stopping.")
    run.update(worker_pid=worker_pid,web_pid=web_pid,parent_pid=os.getppid())
    print(f"Worker PID {worker_pid}, web PID {web_pid}, parent PID {run['parent_pid']}. "
          "Monitoring the shared interpreter once.",flush=True)


class Feed(threading.Thread):
    """A real HTTP consumer. Re-login at each reconnect and resume after the last sampled time."""
    def __init__(self,base):
        super().__init__(daemon=True)
        self.base=base
        self.stop_requested=threading.Event()
        self.drop=threading.Event()
        self.ready=threading.Event()
        self.last=None
        self.count=self.connections=0
        self.errors=[]

    def run(self):
        while not self.stop_requested.is_set():
            try:
                with login(self.base) as client:
                    if self.last is not None:
                        client.headers["Last-Event-ID"]=str(self.last)
                    with client.get(self.base+"/sandbox/stream",params={"well":3,"tags":"BT_STEADY,TP,CP","mode":"worker"},
                                    stream=True,timeout=25) as stream:
                        stream.raise_for_status()
                        self.connections+=1
                        self.ready.set()
                        for line in stream.iter_lines(chunk_size=32):
                            if self.stop_requested.is_set() or self.drop.is_set():
                                self.drop.clear()
                                break
                            if line.startswith(b"data: "):
                                row=json.loads(line[6:])
                                if "values" in row:
                                    if self.last is not None and row["time"]<=self.last:
                                        raise RuntimeError("Repeated stream timestamp")
                                    self.last=row["time"]
                                    self.count+=1
            except Exception as exc:
                if not self.stop_requested.is_set():
                    self.errors.append(type(exc).__name__)
                    self.stop_requested.wait(1)


def diagnostics(audit, schedule, start):
    delays={}
    for name,after,duration,tag,word in schedule:
        t=start+after*1000
        delays[name]=next(((e["ts"]-t)/1000 for e in audit["events"]
                           if e["stream"]=="90001."+tag and e["state"]==word
                           and t<=e["ts"]<t+duration*1000 and e["kind"] in ("enter","signal_lost")),None)
    steady=sum(e["stream"]=="90001.BT_STEADY" and e["kind"] in ("enter","signal_lost") for e in audit["events"])
    return delays,steady


def summarize(folder,run,rows,feed,audit=None,problem=""):
    complete=run["elapsed"]>=run["seconds"]
    issues=[]
    if problem:
        issues.append(problem)
    if feed and feed.errors:
        issues.append(f"Check {len(feed.errors)} feed errors. First was {feed.errors[0]}.")
    delay,steady={},None
    if audit:
        delay,steady=diagnostics(audit,run["schedule"],run["start"])
        if not audit["ok"]:
            issues.append("Inspect the first mismatched row before trusting the totals.")
        if audit["live_numeric_results"]==0:
            issues.append("Increase the warm-up so numeric comparisons include new bars.")
        if steady:
            issues.append("Check unexpected alarms on the steady tag.")
        if any(v is None for v in delay.values()):
            issues.append("Check the missing test states and the time each signal was available.")
        if not feed or not feed.count or feed.connections<=run["drops"]:
            issues.append("Review the signed stream reconnects and last received timestamp.")
    verdict="STOPPED" if problem else "CHECK" if issues else "PASS" if audit and complete else "IN PROGRESS"
    lines=[f"# {verdict} · Synthetic overnight check","",
        f"Covered {run['elapsed']:,} of {run['seconds']:,} requested seconds at {run['speed']:g}×. "
        f"Completed the full interval: {'yes' if complete else 'no'}. {run['sleep']}",
        "",f"Run folder `{run['folder']}`. All 508 field streams and 14 bench streams were scheduled. "
        "A simulated null is a recorded slot. A lost row means a scheduled slot was absent.",
        "",f"Worker restarts {run['restarts']}. Requested stream drops {run['drops']}. "
        f"HTTP connections {feed.connections if feed else 0}. Stream updates consumed {feed.count if feed else 0}."]
    if "worker_pid" in run:
        lines+=["",f"Worker PID {run['worker_pid']}, web PID {run['web_pid']}, parent PID {run['parent_pid']}. "
               "The worker and web server share one interpreter. Its memory is counted once. "
               "The parent is excluded."]
    if "peak_bytes" in run:
        metric="larger of working set and private committed memory" if sys.platform=="win32" else "resident memory"
        lines+=["",f"Highest sampled {metric} was {run['peak_bytes']/1e6:.2f} MB. "
               f"Stop above {MEMORY_LIMIT_BYTES:,} bytes. The table shows minute samples only."]
    if run["quick"]:
        lines+=["","Short test. Freeze and signal loss use 30 and 15 seconds. Worker restarts every three minutes and feed drops every two. This tests recovery with a compressed schedule."]
    if rows:
        lines+=["","## Performance","","| Metric | First minute | Last minute | Peak | Change |","|---|---:|---:|---:|---:|"]
        for key in ("memory_MB","lag_s","database_MB","slowest_save_ms","readings_per_s"):
            values=[row[key] for row in rows]
            lines.append(f"| {key} | {values[0]} | {values[-1]} | {max(values)} | {values[-1]-values[0]:+.2f} |")
        lines+=["",f"Opened {sum(r['opened'] for r in rows)} alarm periods and closed {sum(r['closed'] for r in rows)}. "
               f"Errors recorded {sum(r['errors'] for r in rows)}. Growth is measured from minute one to the last minute. This alone cannot establish a memory leak."]
    if audit:
        lines+=["","## Reconciliation","",
            f"Scheduled {audit['expected']:,}, counted {audit['counted']:,}, missing {audit['missing']}, duplicate or excess {audit['duplicates']}. "
            f"Live Q17 rebuild and volume check found {audit['bad_bars']} differences across {audit['checked_bars']:,} bars.",
            "",f"Full batch recalculation found {audit['bad_results']} differences in {audit['checked_results']:,} comparisons at 1e-9 tolerance. "
            f"{audit['numeric_results']:,} had numbers, including {audit['live_numeric_results']:,} after the start. "
            f"The independent warm-up used {audit['warmup_readings']:,} earlier samples and {audit['warmup_bars']} bars.",
            "",f"Steady tag alarms {steady}.","","| Scheduled event | Expected state | Delay from onset |","|---|---|---:|"]
        for name,_,_,_,state in run["schedule"]:
            lag=delay[name]
            lines.append(f"| {name} | {state} | "+("Missing" if lag is None else f"{lag:g} s")+" |")
    else:
        lines+=["","Full recount, event timing and batch comparisons have not completed."]
    lines+=["","## First three follow-ups",""]
    advice=issues+["Repeat at normal speed on the Windows laptop with the lid open.",
                   "Review peak lag alongside the longest save in minutes.csv.",
                   "Repeat with longer history to exercise the 30-day rank after warm-up."]
    if not run["quick"]:
        advice=issues+["Compare the memory trend with the previous full run.",
                       "Inspect the minute with the slowest save and the queue lag.",
                       "Check timing against the local demonstration thresholds before changing any rules."]
    lines += [f"{i}. {msg}" for i,msg in enumerate(advice[:3],1)]
    for p in (folder/"REPORT.md",folder.parent/"REPORT.md"):
        temp=p.with_suffix(".tmp")
        temp.write_text("\n".join(lines)+"\n",encoding="utf-8")
        temp.replace(p)
    print(f"{verdict} {run['elapsed']} seconds. {folder.parent/'REPORT.md'}",flush=True)
    return verdict


def record(folder, rows, row):
    with (folder/"minutes.csv").open("a",encoding="utf-8",newline="") as fh:
        writer=csv.DictWriter(fh,fieldnames=list(row))
        if not rows:
            writer.writeheader()
        writer.writerow(row)
    rows.append(row)
    print(" ".join(f"{k}={v}" for k,v in row.items()),flush=True)


def execute(port, seconds, speed, quick):
    from live.worker import Worker
    from live.check_worker import SCHEDULE
    folder=ROOT/"overnight"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    folder.mkdir(parents=True)
    print("Plug in the laptop and leave the lid open. Stop with Ctrl+C.",flush=True)
    path=folder/"live.db"
    os.environ["BETA_LIVE_DB"]=str(path)
    schedule=QUICK if quick else [(k,t*60,n*60,tag,word) for k,t,n,tag,word in SCHEDULE]
    run=dict(folder=folder.name,seconds=seconds,elapsed=0,speed=speed,restarts=0,drops=0,quick=quick,
             schedule=schedule,sleep="Not started.",start=0)
    rows=[]
    feed=worker=audit=server=None
    issue=""
    summarize(folder,run,rows,None)
    try:
        guard(folder,run)
        with reserve(port) as sock, awake() as note:
            run["sleep"]=note
            module=prepare()
            guard(folder,run)
            # Quick tests span a UTC close even when started in the middle of a quarter hour.
            now=int(time.time())
            start=((now//900+2)*900-60 if quick else now)*1000
            run["start"]=start
            worker=Worker(path,start,quick=quick)
            worker.prewarm()
            for name,t,duration,_,_ in schedule:
                worker.trigger(name,start+t*1000,duration*1000)
            with serve(module,sock) as (base,server), ExitStack() as on_stop:
                bind_roles(run,server)
                guard(folder,run)
                summarize(folder,run,rows,None)
                print("Local dashboard",base+"/workbench",flush=True)
                feed=Feed(base)
                feed.start()
                # Prevent reconnects before Uvicorn starts closing streams, including on guard failure.
                on_stop.callback(feed.stop_requested.set)
                if not feed.ready.wait(timeout=10):
                    raise RuntimeError("The signed feed did not open.")
                restart=180 if quick else 5400
                reconnect=120 if quick else 1800
                began=time.monotonic()
                total=opens=closes=errors=0
                slow=0.
                last=0
                while last<seconds:
                    if not server.is_alive():
                        raise RuntimeError("Web server stopped.")
                    target=began+(last+1)/speed
                    time.sleep(max(0,target-time.monotonic()))
                    ticks=min(seconds,last+(60-last%60),max(last+1,int((time.monotonic()-began)*speed)))
                    guard(folder,run)
                    stats=worker.tick(start+ticks*1000)
                    total+=stats["readings"]
                    opens+=stats["opened"]
                    closes+=stats["closed"]
                    slow=max(slow,stats["save_ms"])
                    run["elapsed"]=last=ticks
                    used=guard(folder,run)
                    if ticks%60==0 or ticks==seconds:
                        lag=max(0,(time.monotonic()-began)*speed-ticks)
                        size=sum(f.stat().st_size for f in folder.glob("live.db*") if f.is_file())
                        record(folder,rows,dict(seconds=ticks,readings_per_s=round(total/(ticks%60 or 60),3),
                              lag_s=round(lag,3),memory_MB=round(used/1e6,2),database_MB=round(size/1e6,2),
                              worker_pid=run["worker_pid"],web_pid=run["web_pid"],parent_pid=run["parent_pid"],
                              slowest_save_ms=round(slow,3),errors=len(feed.errors)-errors,opened=opens,closed=closes))
                        errors=len(feed.errors)
                        total=opens=closes=0
                        slow=0.
                        if ticks%3600==0:
                            summarize(folder,run,rows,feed)
                        if ticks<seconds and ticks%restart==0:
                            worker.close()
                            worker=Worker(path)
                            if worker.until_ms!=start+ticks*1000:
                                raise RuntimeError("Checkpoint moved during a restart.")
                            run["restarts"]+=1
                        if ticks<seconds and ticks%reconnect==0:
                            feed.drop.set()
                            run["drops"]+=1
            feed.join(timeout=4)
            guard(folder,run)
            print("Rebuilding completed bars and checking each published calculation.",flush=True)
            audit=worker.audit()
            guard(folder,run)
            (folder/"audit.json").write_text(json.dumps(audit,indent=2,allow_nan=False),encoding="utf-8")
    except KeyboardInterrupt:
        issue="Stopped at the keyboard."
    except Exception as exc:
        issue=str(exc) or type(exc).__name__
    finally:
        if feed:
            feed.stop_requested.set()
            if feed.ident is not None and feed.is_alive():
                feed.join(timeout=4)
        if worker:
            worker.close()
        if server and server.is_alive():
            issue=(issue+" Web thread did not finish in time. Ending the interpreter.").strip()
    if issue:
        print(issue,flush=True)
    verdict=summarize(folder,run,rows,feed,audit,issue)
    return 0 if verdict=="PASS" else 1


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    length=ap.add_mutually_exclusive_group()
    length.add_argument("--hours",type=float,help="Wall hours at speed 1. Default 9.")
    length.add_argument("--minutes",type=int,help="Simulated minutes. Use 10 for a short systems check.")
    ap.add_argument("--speed",type=float,help="Simulated seconds per real second. Default 60 for minutes, 1 for hours.")
    ap.add_argument("--port",type=int,default=8001)
    args=ap.parse_args()
    quick=args.minutes is not None
    seconds=args.minutes*60 if quick else int((args.hours if args.hours is not None else 9)*3600)
    speed=args.speed if args.speed is not None else (60 if quick else 1)
    if not 0<speed<=120 or seconds<=0 or seconds>86400:
        ap.error("Choose up to 24 hours and a speed above zero and at most 120.")
    check()
    return execute(args.port,seconds,speed,quick)


if __name__=="__main__":
    raise SystemExit(main())

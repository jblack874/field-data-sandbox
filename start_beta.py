"""Start the local-only synthetic Beta. No shell activation or system settings are required."""
from __future__ import annotations

import argparse
import csv
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import threading
import time

ROOT=Path(__file__).resolve().parent
HOST="127.0.0.1"


def check():
    if sys.version_info < (3,11):
        raise RuntimeError("Use Python 3.11 or newer in the project virtual environment.")
    names=(ROOT/"requirements.txt").read_text(encoding="utf-8").splitlines()
    missing=[name for name in names if name and not name.startswith("#") and not importlib.util.find_spec(name)]
    if missing:
        raise RuntimeError("Missing packages "+", ".join(missing)+". Run .\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt")


def reserve(port):
    sock=socket.socket()
    try:
        if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        sock.bind((HOST,port))
        sock.listen(128)
    except OSError as exc:
        sock.close()
        raise RuntimeError(f"Port {port} is busy or unavailable. Stop the other server with Ctrl+C or choose --port 8002.") from exc
    return sock


def ensure_sample():
    path=ROOT/"data"
    if not path.exists() or not any(path.iterdir()):
        print("Making a seven-day synthetic sample in the empty data folder.",flush=True)
        subprocess.run([sys.executable,str(ROOT/"make_sample.py")],cwd=ROOT,check=True)
    elif not any(path.glob("*.csv")):
        raise RuntimeError("The data folder contains files but no sample CSVs. Nothing was changed. Use a fresh project folder.")


def prepare():
    ensure_sample()
    import app
    return _load_history(app, ROOT/"data")


@contextmanager
def history(linked=False):
    """Select one history for the entire launch, including cached queries and replay."""
    if not linked:
        yield prepare()
        return

    import app
    data, state = ROOT/"data_linked", ROOT/"userdata_linked"
    for path in (data, state):
        if path.resolve() != path:
            raise RuntimeError(f"Replace the link or junction at {path.name} with a separate folder.")
    if state.is_dir() and any(p.resolve() != p for p in state.iterdir()):
        raise RuntimeError("Remove links from userdata_linked before starting linked history.")
    for device in app.DEVICES:
        path = data / f"{device['id']}.csv"
        if path.resolve() != path or not path.is_file():
            raise RuntimeError(f"Missing or linked {path}. Run python gen_linked.py first.")
        header = ["dateTime", *app.FIELDS[device["typeCode"]]]
        with path.open(encoding="utf-8", newline="") as fh:
            rows = csv.reader(fh)
            if next(rows, None) != header or len(next(rows, [])) != len(header):
                raise RuntimeError(f"Invalid or empty linked history file {path}.")

    # app.channel and the Workbench storage factory resolve these paths at call time.
    original = app.DATA, app.USERDATA, app.RESULTS
    previous_live = os.environ.get("BETA_LIVE_DB")
    try:
        app.DATA, app.USERDATA, app.RESULTS = data, state, state/"results"
        os.environ["BETA_LIVE_DB"] = str(state/"live.db")
        print("Serving linked history from data_linked.", flush=True)
        yield _load_history(app, data)
    finally:
        app.DATA, app.USERDATA, app.RESULTS = original
        if previous_live is None:
            os.environ.pop("BETA_LIVE_DB", None)
        else:
            os.environ["BETA_LIVE_DB"] = previous_live


def _load_history(app, data):
    from db.load import connect,load
    app.USERDATA.mkdir(parents=True,exist_ok=True)
    path=app.USERDATA/"beta.db"
    stamp=app.USERDATA/"beta-source.json"
    inputs=sorted(data.glob("*.csv"))
    inputs+=[ROOT/"config"/name for name in ("testbench.json","devices.json","tags.json")]
    inputs+=sorted((ROOT/"calc").glob("*.py"))+sorted((ROOT/"db").glob("*.py"))
    signature={p.relative_to(ROOT).as_posix():[p.stat().st_size,p.stat().st_mtime_ns] for p in inputs}
    if path.exists() and path.stat().st_size:
        try:
            with sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True) as probe:
                probe.execute("SELECT B30 FROM beta_wide LIMIT 1")
                probe.execute("SELECT needs_attention FROM signal_state LIMIT 1")
                ready=probe.execute("SELECT row_count FROM table_stats WHERE name='raw_reading'").fetchone()
            probe.close()
        except sqlite3.Error as exc:
            raise RuntimeError("Old or unreadable beta.db. Keep the original. With the app stopped, move beta.db and its matching -wal and -shm files to a backup folder and start again.") from exc
        if ready and ready[0] and stamp.exists() and stamp.read_text(encoding="utf-8")==json.dumps(signature):
            print("Using the existing Beta history.",flush=True)
            return app
    print(f"Building {app.USERDATA.name}/beta.db. Leave this window open.",flush=True)
    db=connect(path)
    try:
        counts=load(db,app.field)
        if not counts["raw_reading"]:
            raise RuntimeError("No synthetic readings were found. Check that you opened the project root.")
        stamp.write_text(json.dumps(signature),encoding="utf-8")
        print(f"Loaded {counts['raw_reading']:,} readings.",flush=True)
    finally:
        db.close()
    return app


def login(base):
    import requests
    client=requests.Session()
    client.trust_env=False
    client.params={"companyId":os.getenv("SANDBOX_COMPANY","000")}
    reply=client.post(base+"/zdapi/auth/login",params={"username":os.getenv("SANDBOX_USER","demo"),
                      "password":os.getenv("SANDBOX_PASS","demo")},timeout=8)
    reply.raise_for_status()
    client.headers["Authorization"]="Bearer "+reply.json()["token"]
    return client


@contextmanager
def serve(module,sock):
    import uvicorn
    stopping=threading.Event()
    module.app.state.beta_stopping=stopping
    config=uvicorn.Config(module.app,access_log=False,log_level="warning",timeout_graceful_shutdown=3)
    server=uvicorn.Server(config)
    base=f"http://{HOST}:{sock.getsockname()[1]}"
    def run_web():
        # Capture the PID in the serving thread, even with a Windows venv redirector.
        thread.process_id=os.getpid()
        server.run(sockets=[sock])
    thread=threading.Thread(target=run_web,name="beta-web",daemon=True)
    thread.start()
    try:
        end=time.monotonic()+30
        while not server.started and thread.is_alive() and time.monotonic()<end:
            time.sleep(.05)
        if not server.started:
            raise RuntimeError("The web server did not finish starting.")
        yield base,thread
    finally:
        stopping.set()
        server.should_exit=True
        thread.join(timeout=8)
        if thread.is_alive():
            print("Web shutdown took longer than eight seconds. Close any open feed.")


def ready(base):
    with login(base) as client:
        response=client.get(base+"/sandbox/health",timeout=12)
        response.raise_for_status()
        states={s["name"]:s["status"] for s in response.json()["services"]}
        if any(states.get(s)!="ok" for s in ["API","SQLite","Replay","Worker"]):
            raise RuntimeError(f"Some services are not ready. Check /sandbox/health. {states}")


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port",type=int,default=8001)
    ap.add_argument("--linked", action="store_true",
                    help="Serve data_linked/ with its own userdata_linked/ databases.")
    args=ap.parse_args()
    check()
    with reserve(args.port) as sock, history(args.linked) as module:
        from live.worker import Worker
        path=module.USERDATA/"live.db"
        os.environ["BETA_LIVE_DB"]=str(path)
        try:
            worker=Worker(path)
        except (ValueError,sqlite3.DatabaseError) as exc:
            raise RuntimeError("The existing live database could not start. Keep a backup of live.db and its companion files and review the reported version.") from exc
        with worker:
            if worker.until_ms==worker.start_ms:
                worker.prewarm()
            first=True
            while worker.until_ms<int(time.time())*1000:
                if first and time.time()*1000-worker.until_ms>60000:
                    print("Replaying the time since the last checkpoint.",flush=True)
                worker.tick(min(worker.until_ms+60000,int(time.time())*1000))
                first=False
            with serve(module,sock) as (base,thread):
                ready(base)
                print(f"Ready at {base}/workbench   API examples at {base}/docs",flush=True)
                print("Leave this window open. Ctrl+C stops the worker and server.",flush=True)
                while thread.is_alive():
                    now=int(time.time())*1000
                    if now>worker.until_ms:
                        worker.tick(now)
                    time.sleep(.25)
                raise RuntimeError("The web server stopped unexpectedly.")


if __name__=="__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped. The last committed checkpoint is safe.")
    except Exception as exc:
        print(f"Could not start or continue Beta. {exc}",file=sys.stderr)
        sys.exit(1)

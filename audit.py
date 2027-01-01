r"""Field Data Sandbox audit. Read-only: it changes no data, settings or saved work.

Run in the VS Code terminal:   .\.venv\Scripts\python.exe audit.py
"""
import importlib.util, json, os, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

ROOT, PORT = Path(__file__).resolve().parent, int(os.getenv("AUDIT_PORT", "8001"))
BASE, COMPANY = f"http://127.0.0.1:{PORT}", os.getenv("SANDBOX_COMPANY", "000")
PAGE = ["workbench.html", "workbench.js", "workbench.css", "page.css", "page-lang.js", "page-streams.js", "page-tips.js", "page-builder.js", "page-live.js"]
found, token = [], ""
GIT = (ROOT / ".git").exists()
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def note(level, where, what, fix=""):
    """OK = fine, INFO = worth knowing, WAIT = backend not built yet, WARN = look at it, FAIL = broken."""
    found.append((level, where, what, fix))
    print(f"  {level:<5}{where:<11}{what}")


def call(path, body=None, method=None, seconds=60, **query):
    url = f"{BASE}{path}?{urllib.parse.urlencode({'companyId': COMPANY, **query})}"
    head = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    ask = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), head, method=method)
    with urllib.request.urlopen(ask, timeout=seconds) as reply:
        return json.loads(reply.read())


def raw(path, seconds=5):
    with urllib.request.urlopen(BASE + path, timeout=seconds) as reply:
        return reply.read()


def guard(where, check, *args):
    """One broken part must not hide the others."""
    try:
        return check(*args)
    except urllib.error.HTTPError as e:
        note("FAIL", where, f"{check.__name__}: the server answered {e.code}", e.read().decode(errors="replace")[:160])
    except Exception as e:
        note("FAIL", where, f"{check.__name__}: {type(e).__name__}: {e}")


def setup():
    note("OK", "setup", f"Python {sys.version.split()[0]}, {ROOT}")
    missing = [m for m in ("fastapi", "httpx", "numpy", "pandas", "pyarrow", "requests", "uvicorn") if not importlib.util.find_spec(m)]
    if missing:
        note("FAIL", "setup", f"Packages missing: {', '.join(missing)}", r".\.venv\Scripts\python.exe -m pip install -r requirements.txt")
    else:
        note("OK", "setup", "All server packages installed")
    if not GIT:
        note("INFO", "setup", "This folder is a downloaded copy, not a git one, so git pull cannot update it")
    else:
        try:
            branch = subprocess.run(["git", "branch", "--show-current"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
            note("OK", "setup", f"Git branch: {branch or 'unknown'}")
        except OSError:
            note("INFO", "setup", "Git was not found, so the branch is unknown")
    gone = [f for f in PAGE if not (ROOT / "static" / f).exists()]
    if gone:
        note("FAIL", "page files", f"Missing: {', '.join(gone)}", "git checkout main, then git pull" if GIT else "This copy is older than the new page. Use a fresh git clone")
    bad = 0
    files = [ROOT / "app.py", *(p for d in ("calc", "connector", "detectors", "scoring", "db", "live") for p in (ROOT / d).rglob("*.py"))]
    for p in files:
        try:
            compile(p.read_text(encoding="utf-8"), str(p), "exec")
        except (SyntaxError, OSError) as e:
            bad += 1
            note("FAIL", "code", f"{p.relative_to(ROOT)}: {e}")
    if not bad:
        note("OK", "code", f"{len(files)} Python files read without a syntax error")
    have = len(list((ROOT / "data").glob("*.csv")))
    note("OK" if have == 53 else "FAIL", "data", f"{have} of 53 device files", "" if have == 53 else r".\.venv\Scripts\python.exe make_sample.py")


def up():
    try:
        return b"Field Data Sandbox" in raw("/workbench")
    except urllib.error.HTTPError:
        return False
    except (OSError, ValueError):
        return None


def start():
    """Use the server that is running, or start one. Returns (process, log file, usable)."""
    state = up()
    if state:
        note("OK", "server", f"Already running on port {PORT}")
        return None, None, True
    if state is False:
        note("FAIL", "server", f"Port {PORT} is taken by another program", "Close it, or set AUDIT_PORT")
        return None, None, False
    log = tempfile.NamedTemporaryFile("w+", suffix=".log", delete=False, encoding="utf-8", errors="replace")
    began = time.time()
    run = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(PORT), "--no-access-log"], cwd=ROOT, stdout=log, stderr=log)
    while time.time() - began < 60 and run.poll() is None:
        if up():
            note("OK", "server", f"Started on port {PORT} in {time.time() - began:.1f} s")
            return run, log.name, True
        time.sleep(0.4)
    run.kill()
    tail = [x for x in Path(log.name).read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()][-4:]
    note("FAIL", "server", "It did not start", " | ".join(tail))
    return None, log.name, False


def sign_in():
    global token
    token = call("/zdapi/auth/login", method="POST", username=os.getenv("SANDBOX_USER", "demo"), password=os.getenv("SANDBOX_PASS", "demo"))["token"]
    note("OK", "sign-in", "Login works")


def page():
    gone, old = [], []
    for f in PAGE:
        disk = ROOT / "static" / f
        try:
            if disk.exists() and raw(f"/static/{f}") != disk.read_bytes():
                old.append(f)
        except urllib.error.HTTPError:
            gone.append(f)
    if old:
        note("FAIL", "page files", f"The server sends different copies of: {', '.join(old)}", "A server from another folder is on this port. Stop it and run this again")
    if gone:
        note("FAIL", "page files", f"Not served: {', '.join(gone)}")
    if not old and not gone:
        note("OK", "page files", f"All {len(PAGE)} served, and they match this folder")
    try:
        ask = urllib.request.Request("https://cdn.jsdelivr.net/npm/echarts@5.6.0/dist/echarts.min.js", headers={"Range": "bytes=0-99", "User-Agent": "audit"})
        urllib.request.urlopen(ask, timeout=10).read()
        note("OK", "page files", "Chart library is reachable")
    except Exception as e:
        note("WARN", "page files", f"Chart library not reachable from Python ({type(e).__name__})", "If charts do not draw, check the internet connection or proxy")


def reference():
    ref = call("/sandbox/workbench")
    fns, forms = call("/sandbox/functions")["functions"], call("/sandbox/formulas")["formulas"]
    beta = sum(f.get("library") == "Beta" for f in forms)
    default = sum(f.get("library", "Default") == "Default" for f in forms)
    good = len(ref["tags"]) >= 30 and len(ref["wells"]) == 25 and len(fns) >= 77 and default >= 200
    note("OK" if good else "FAIL", "API", f"{len(ref['tags'])} tags, {len(ref['wells'])} wells, {len(fns)} functions, {default} Default and {beta} Beta formulas")
    return ref, forms


def telemetry(ref):
    """Every stream on every device: readings missing, or stuck while the equipment says it is running."""
    running = {"MTR": ("FLOW", "FLOWING"), "POC": ("WELL", "PUMPING"), "CMP": ("UNIT", "RUNNING")}
    names, seen, gaps, streams, readings, span, slow = [t["names"][0] for t in ref["tags"]], set(), {}, 0, 0, None, 0
    for w in ref["wells"]:
        got, began = {}, time.time()
        for i in range(0, len(names), 30):
            part = call("/sandbox/series", well=w["well"], tags=",".join(names[i:i + 30]))
            got |= part["series"]
        slow, span = max(slow, time.time() - began), part
        for t in ref["tags"]:
            name, device = t["names"][0], w["devices"].get(t["type"], t["type"])
            if (device, name) in seen:
                continue
            seen.add((device, name))
            v, state = got[name]["values"], running.get(t["type"])
            streams, readings, empty = streams + 1, readings + len(v), sum(x is None for x in v)
            if empty == len(v):
                note("FAIL", "telemetry", f"{device} {t['title']}: no readings at all")
            elif empty:
                worst = run = 0
                for x in v:
                    run = run + 1 if x is None else 0
                    worst = max(worst, run)
                gaps.setdefault((device, empty, worst), []).append(t["title"])
            if t["kind"] != "num" or not state:
                continue
            limit, on, run, stuck = (120 if name == "VY" else 12), got[state[0]]["values"], 0, 0
            for i in range(1, len(v)):
                run = run + 1 if v[i] is not None and v[i] == v[i - 1] and on[i] == state[1] else 0
                stuck = max(stuck, run)
            if stuck >= limit:
                note("WARN", "telemetry", f"{device} {t['title']}: stuck for {stuck / 4:g} h while running", "Synthetic faults do this on purpose in 90-day data" if span["count"] > 5000 else "")
    for (device, empty, worst), titles in gaps.items():
        note("WARN", "telemetry", f"{device} {', '.join(titles)}: {empty} readings missing, longest gap {worst / 4:g} h")
    days = span["count"] * span["step"] / 86400000
    note("OK", "telemetry", f"Checked {streams} streams, {readings:,} readings, {days:g} days. Slowest well took {slow * 1000:.0f} ms")


def formulas(forms):
    """Run every library formula for real on well 3."""
    bad, blank, slow = 0, [], (0, "")
    for f in forms:
        got = call("/sandbox/calculations/preview", {"source": f["code"], "params": {}, "name": "audit", "well": 3})
        if not got["ok"]:
            bad += 1
            note("FAIL", "formulas", f"{f['id']} {f['name']}: {got['errors'][0]['message']}")
            continue
        slow = max(slow, (got["milliseconds"], f["id"]))
        if all(x is None for o in got["outputs"] for x in o["values"]):
            blank.append(f["id"])
    note("OK" if not bad else "INFO", "formulas", f"{len(forms) - bad} of {len(forms)} ran. Slowest: {slow[1]} at {slow[0]:.0f} ms")
    if blank:
        note("INFO", "formulas", f"Blank on this data: {', '.join(blank)}", "Usually not enough history")


def states():
    code = ('DP = TP - CP\nS = state(name="S", rules=[("WATCH", DP > 0), ("NORMAL", True)])\noutput("DP", DP, unit="psi")\n'
            'output("S", S, type="state")\noverlay_state(S)\nalarm(name="A", when=S == "WATCH")')
    got = call("/sandbox/calculations/preview", {"source": code, "params": {}, "name": "audit", "well": 1})
    good = got["ok"] and got["states"] and got["overlays"]
    note("OK" if good else "FAIL", "engine", "States, overlays and alarms work" if good else f"State test failed: {got.get('errors')}")
    unsafe = call("/sandbox/calculations/preview", {"source": "import os", "params": {}, "name": "audit", "well": 1})
    note("FAIL" if unsafe["ok"] else "OK", "engine", "Accepted an import, which must never run" if unsafe["ok"] else "Refuses imports")
    call("/sandbox/calculations"), call("/sandbox/layouts")
    note("OK", "saved work", "Saved calculations and layouts can be read")


def contract():
    """Routes ChatGPT's backend adds. Missing ones are expected until it is merged."""
    for path, label in (("/sandbox/health", "Service status"), ("/sandbox/testbench", "Test bench streams")):
        try:
            got = call(path)
            note("OK", "backend", f"{label} answers")
            for s in got.get("services", []) if path.endswith("health") else []:
                level = {"ok": "OK", "draft": "INFO", "late": "WARN"}.get(s["status"], "FAIL")
                note(level, "service", f"{s['name']}: {s['status']}", s.get("note") or "")
        except urllib.error.HTTPError as e:
            note("WAIT" if e.code == 404 else "FAIL", "backend", f"{label}: {'not on this server yet' if e.code == 404 else e.code}")
    try:
        ask = urllib.request.Request(f"{BASE}/sandbox/stream?companyId={COMPANY}&well=3&tags=TP&speed=3600", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(ask, timeout=10) as reply:
            first = reply.readline().decode().strip()
        note("OK" if "hello" in first else "FAIL", "backend", f"Live feed answers with: {first[:60]}")
    except urllib.error.HTTPError as e:
        note("WAIT" if e.code == 404 else "FAIL", "backend", f"Live feed: {'not on this server yet' if e.code == 404 else e.code}")


print("\nField Data Sandbox audit\n")
guard("setup", setup)
server, log, usable = start()
if usable:
    guard("sign-in", sign_in)
    guard("page files", page)
    if token:
        ref = guard("API", reference)
        if ref:
            print("  ...   reading every stream and running every formula")
            guard("telemetry", telemetry, ref[0])
            guard("formulas", formulas, ref[1])
        guard("engine", states)
        guard("backend", contract)
if log and usable:
    crashes = Path(log).read_text(encoding="utf-8", errors="replace").count("Traceback (most recent call last)")
    note("FAIL" if crashes else "OK", "server", f"{crashes} crashes in the server log{f': {log}' if crashes else ''}")

count = {k: sum(x[0] == k for x in found) for k in ("FAIL", "WARN", "WAIT", "INFO", "OK")}
print("\n" + "=" * 78)
print("BROKEN. Fix the FAIL rows first." if count["FAIL"] else "WORKING, with warnings to look at." if count["WARN"] else "WORKING.", " ".join(f"{k} {v}" for k, v in count.items()))
for level in ("FAIL", "WARN", "WAIT"):
    for _, where, what, fix in (x for x in found if x[0] == level):
        print(f"\n{level:<5}{where:<11}{what}" + (f"\n{'':<16}> {fix}" if fix else ""))
print("=" * 78)
if usable:
    print(f"\nOpen  {BASE}/workbench   (user demo, password demo, company 000)\n")
if server:
    print("The server stays up while this window is open. Press Ctrl+C to stop it.")
    try:
        server.wait()
    except KeyboardInterrupt:
        server.terminate()
sys.exit(1 if count["FAIL"] else 0)

from types import SimpleNamespace

import pytest

import overnight as run


def test_guard(monkeypatch,tmp_path):
    monkeypatch.setattr(run.shutil,"disk_usage",lambda f:SimpleNamespace(free=4_000_000_000))
    with pytest.raises(RuntimeError,match="5 GB"):
        run.guard(tmp_path)
    monkeypatch.setattr(run.shutil,"disk_usage",lambda f:SimpleNamespace(free=6_000_000_000))
    monkeypatch.setattr(run,"memory",lambda:3_000_000_001)
    with pytest.raises(RuntimeError,match="3 GB"):
        run.guard(tmp_path)


def test_sleep_restored_after_error(monkeypatch):
    calls=[]
    def sleep(mask):
        calls.append(mask)
        return 0x80000000
    monkeypatch.setattr(run.sys,"platform","win32")
    monkeypatch.setattr(run.ctypes,"windll",SimpleNamespace(kernel32=SimpleNamespace(SetThreadExecutionState=sleep)),raising=False)
    with pytest.raises(ValueError):
        with run.awake():
            raise ValueError
    assert calls==[0x80000001,0x80000000]


def test_missed_events_are_visible():
    delay,count=run.diagnostics({"events":[]},run.QUICK,0)
    assert count==0 and len(delay)==5 and set(delay.values())=={None}


@pytest.mark.parametrize("rss,private,expected",[
    (11000000,3000000001,3000000001),
    (3000000001,11000000,3000000001),
    (1800000000,1800000000,1800000000),
])
def test_windows_reads_current_handle_once(rss,private,expected):
    import ctypes
    calls=[]
    def current():
        return ctypes.c_void_p(-1).value
    def info(handle,ptr,size):
        assert handle==ctypes.c_void_p(-1).value
        counters=ctypes.cast(ptr,ctypes.POINTER(run.WindowsCounters)).contents
        assert size==counters.cb==8+9*ctypes.sizeof(ctypes.c_size_t)
        counters.rss,counters.private=rss,private
        calls.append(handle)
        return 1
    fake=SimpleNamespace(kernel32=SimpleNamespace(GetCurrentProcess=current),
                         psapi=SimpleNamespace(GetProcessMemoryInfo=info))
    assert run.windows_memory(fake)==expected
    assert current.restype is ctypes.c_void_p and len(calls)==1


@pytest.mark.parametrize("ok",[0,1])
def test_windows_invalid_memory_stops(ok):
    def current():
        return -1
    def info(handle,ptr,size):
        return ok  # Even success with unpopulated counters must stop.
    with pytest.raises(RuntimeError,match="Cannot measure"):
        run.windows_memory(SimpleNamespace(kernel32=SimpleNamespace(GetCurrentProcess=current),
                                           psapi=SimpleNamespace(GetProcessMemoryInfo=info)))


def test_reject_unmonitored_web_process():
    import os
    with pytest.raises(RuntimeError,match="monitored worker"):
        run.bind_roles({},SimpleNamespace(process_id=os.getpid()+1,is_alive=lambda:True))


def test_memory_exact_boundary(tmp_path,monkeypatch):
    monkeypatch.setattr(run.shutil,"disk_usage",lambda f:SimpleNamespace(free=5_000_000_000))
    monkeypatch.setattr(run,"memory",lambda:3_000_000_000)
    assert run.guard(tmp_path)==3_000_000_000


def test_memory_stop_closes_real_worker_and_server():
    """Use this interpreter's venv launch path. No need to allocate three gigabytes."""
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory(prefix="test-stop-",dir=run.ROOT) as folder:
        _verify_stop(Path(folder))


def _verify_stop(tmp_path):
    import os
    import re
    import socket
    import subprocess
    import sys
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    env=dict(os.environ,PYTHONPATH=os.pathsep.join([str(root),os.environ.get("PYTHONPATH","")]))
    child=subprocess.run([sys.executable,str(Path(__file__).resolve()),str(tmp_path)],cwd=root,
                          env=env,timeout=90,text=True,encoding="utf-8",errors="replace",
                          stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    assert child.returncode==1,child.stdout
    report=(tmp_path/"overnight"/"REPORT.md").read_text(encoding="utf-8")
    assert report.startswith("# STOPPED") and "Memory stop" in report,child.stdout
    ids=re.search(r"Worker PID (\d+), web PID (\d+), parent PID (\d+)",report)
    assert ids,report
    worker,web,parent=ids.groups()
    assert worker==web!=parent and f"Memory stop for Python PID {worker}" in report
    assert f"REAL_TICK {worker}" in child.stdout and f"CLOSED {worker}" in child.stdout
    assert "WEB_THREAD_STOPPED" in child.stdout and "FEED_STOPPED" in child.stdout
    assert "timeout graceful shutdown exceeded" not in child.stdout,child.stdout
    port=int(re.search(r"Local dashboard http://127\.0\.0\.1:(\d+)/",child.stdout)[1])
    with socket.socket() as sock:
        sock.settimeout(1)
        assert sock.connect_ex(("127.0.0.1",port))!=0
    print(ids[0], "Memory stop confirmed. Worker, server and feed stopped.")


if __name__=="__main__":
    # Exercise real memory telemetry, a real SQLite transaction and real loopback FastAPI.
    # Only this short-lived test process lowers the stop limit, after its first tick.
    import os
    import sys
    import threading
    from pathlib import Path
    import app
    from live.worker import Worker
    run.ROOT=Path(sys.argv[1])
    app.USERDATA=run.ROOT/"userdata"
    run.prepare=lambda:app  # This test needs no history database.
    original_tick,original_close=Worker.tick,Worker.close
    def tick(self,*args,**kwargs):
        stats=original_tick(self,*args,**kwargs)
        print("REAL_TICK",os.getpid())
        run.MEMORY_LIMIT_BYTES=1
        return stats
    def close(self):
        original_close(self)
        print("CLOSED",os.getpid())
    Worker.tick,Worker.close=tick,close
    result=run.execute(0,60,60,True)
    threads=threading.enumerate()
    if not any(t.name=="beta-web" for t in threads):
        print("WEB_THREAD_STOPPED")
    if not any(isinstance(t,run.Feed) for t in threads):
        print("FEED_STOPPED")
    raise SystemExit(result)

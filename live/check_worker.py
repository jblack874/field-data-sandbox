"""Run nine hours of synthetic data without waiting nine hours. No web server or outside services."""
from pathlib import Path
import json
import sys
import tempfile
import time

from live.generator import FIELD_STREAMS
from live.worker import Worker

START = 1780271940000
MINUTE = 60_000
SCHEDULE = [
    ("hard_drop", 12, 10, "BT_HARD_DROP", "LOW"),
    ("v_snap", 44, 3, "BT_V_SNAP", "LOW"),
    ("frozen", 125, 185, "BT_FROZEN", "FROZEN"),
    ("lost", 260, 55, "BT_LOST", "NO_SIGNAL"),
    ("shut_in", 432, 30, "BT_SHUT_IN", "EXPECTED_DOWN"),
]


def peak_mib():
    try:
        import resource
    except ImportError:
        return None
    scale = 1024 ** 2 if sys.platform == "darwin" else 1024
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / scale, 2)


def run(folder):
    path = Path(folder) / "synthetic.db"
    began = time.monotonic()
    with Worker(path, START) as worker:
        worker.prewarm()
        for name, minute, duration, _, _ in SCHEDULE:
            worker.trigger(name, START + minute * MINUTE, duration * MINUTE)
    slowest = replay_writes = 0
    for block in range(6):
        with Worker(path) as worker:
            for i in range(90):
                minute = block * 90 + i + 1
                counters = worker.tick(START + minute * MINUTE)
                slowest = max(slowest, counters["save_ms"])
                if minute == 60:
                    before = worker.store.writes()
                    for _ in range(2):
                        for t in range(START, START + 60 * MINUTE, MINUTE):
                            worker.ingest(worker.generator.readings(t, t + MINUTE), t + MINUTE)
                    replay_writes = worker.store.writes() - before
            print(f"Minute {minute}, {worker.total:,} readings stored.", flush=True)
            if block == 5:
                memory = peak_mib()
                size = sum(f.stat().st_size for f in path.parent.glob("synthetic.db*"))
                audit = worker.audit()
    events = audit.pop("events")
    delays = {}
    for name, minute, duration, tag, word in SCHEDULE:
        start = START + minute * MINUTE
        delays[name] = next(((event["ts"] - start) / 1000 for event in events
            if event["stream"] == "90001." + tag and event["state"] == word
            and start <= event["ts"] < start + duration * MINUTE), None)
    steady = sum(e["stream"] == "90001.BT_STEADY" and e["kind"] in ("enter", "signal_lost") for e in events)
    audit.update(delays_seconds=delays, steady_alarms=steady, replay_writes=replay_writes,
                 slowest_batch_ms=round(slowest, 2), database_mib=round(size / 1024 ** 2, 2),
                 worker_peak_mib=memory, peak_with_audit_mib=peak_mib(), elapsed_s=round(time.monotonic() - began, 2))
    audit["ok"] = (audit["ok"] and audit["live_numeric_results"] > 0 and replay_writes == 0
                   and audit["b33_field_streams_known"] == len(FIELD_STREAMS)
                   and steady == 0 and all(d is not None for d in delays.values()))
    return audit


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        result = run(temp)
        print(json.dumps(result, indent=2))
        sys.exit(0 if result["ok"] else 1)

"""30-line example external engine for detectors/engine_adapter.py."""

import csv, json, sys
from pathlib import Path

job = Path(sys.argv[-1])
meta = json.loads((job / "job.json").read_text(encoding="utf-8"))
devices = list(csv.DictReader((job / "devices.csv").open(encoding="utf-8")))
rows = []
for idx, dev in enumerate(devices[:1], start=1):
    csv_path = job / "input" / f"{dev['deviceId']}.csv"
    if not csv_path.exists():
        continue
    recs = list(csv.DictReader(csv_path.open(encoding="utf-8")))
    if not recs:
        continue
    last_t = recs[-1]["time"]
    rows.append({
        "eventId": f"ENG-{idx:05d}", "deviceId": dev["deviceId"], "kind": "DATA_PROBLEM",
        "type": "UNKNOWN", "startTime": last_t, "endTime": last_t, "detectedAt": last_t,
        "score": "0.10", "fields": "F1", "reason": f"Example engine heartbeat check at {last_t}.",
    })
cols = meta["event_columns"]
with (job / "events.csv").open("w", encoding="utf-8", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)

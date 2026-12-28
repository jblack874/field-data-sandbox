"""Write 7 days of clean placeholder data (no faults) so the site has something to show."""
import csv, json, math, random
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
tags = json.loads((ROOT / "config/tags.json").read_text())
out = ROOT / "data"
out.mkdir(exist_ok=True)
if any(out.glob("*.csv")):
    raise SystemExit("data/ already has CSV files, leaving them alone")
for d in json.loads((ROOT / "config/devices.json").read_text()):
    rng, fields = random.Random(d["id"]), tags[d["typeCode"]]["fields"]
    base = {f["id"]: f["sample"] * rng.uniform(.85, 1.1) if f["dataType"] == "NUMBER"
            else f["sample"] for f in fields}
    with open(out / f"{d['id']}.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["dateTime"] + [f["id"] for f in fields])
        for i in range(7 * 96):
            t = datetime(2026, 12, 1) + timedelta(minutes=15 * i)
            day = math.sin(2 * math.pi * i / 96)
            w.writerow([t.strftime("%Y-%m-%d %H:%M:%S")] + [
                f"{base[f['id']] * (1 + .01 * day + rng.gauss(0, .006)):.3f}"
                if f["dataType"] == "NUMBER" else base[f["id"]] for f in fields])
print("Sample data written")

"""Check every CSV in data/ against config/ before serving it. Does not read answer_key/."""
import csv, json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
tags = json.loads((ROOT / "config/tags.json").read_text())
devices = json.loads((ROOT / "config/devices.json").read_text())
bad = []
extra = {p.stem for p in (ROOT / "data").glob("*.csv")} - {str(d["id"]) for d in devices}
bad += [f"{e}.csv: not a device in devices.json" for e in sorted(extra)]
rows = 0
for d in devices:
    p, fields = ROOT / "data" / f"{d['id']}.csv", tags[d["typeCode"]]["fields"]
    if not p.exists():
        bad.append(f"{p.name}: missing")
        continue
    with open(p, newline="") as fh:
        r = csv.reader(fh)
        if next(r, None) != ["dateTime"] + [f["id"] for f in fields]:
            bad.append(f"{p.name}: header does not match tags.json")
            continue
        prev = None
        for n, row in enumerate(r, 2):
            rows += 1
            try:
                t = datetime.strptime(row[0], "%Y-%m-%d %H:%M:%S")
                assert prev is None or t > prev, "timestamps not increasing"
                assert len(row) == len(fields) + 1, "wrong column count"
                for f, v in zip(fields, row[1:]):
                    if v and f["dataType"] == "NUMBER":
                        float(v)
                    if v and f["dataType"] == "BOOLEAN":
                        assert v in ("true", "false"), f"{f['id']} must be true/false"
                prev = t
            except (ValueError, AssertionError, IndexError) as e:
                bad.append(f"{p.name} line {n}: {e}")
                break
        if prev is None:
            bad.append(f"{p.name}: no valid rows")
print("\n".join(bad) or f"PASS: {len(devices)} devices, {rows:,} rows")
raise SystemExit(bool(bad))

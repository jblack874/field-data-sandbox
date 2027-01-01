# Synthetic live worker

The normal launcher runs this worker and the server together. For an isolated worker check from the repo root, use this command.

```powershell
.\.venv\Scripts\python.exe -m live.check_worker
```

It creates a temporary SQLite file, runs nine synthetic hours in one-minute batches, replays the first hour twice and reopens the worker every 90 minutes. It compares the completed bars to the raw readings and the incremental outputs to the batch library. The temporary file goes away after the report. Peak memory is blank where Python's resource module is unavailable. This check does not run the web server or exercise laptop sleep.

## How a reading moves

- The generator uses a shared UTC clock. The start time is included and the end time is excluded. The 508 field streams run every 2, 5 or 30 seconds. The 14 bench streams run every 5 seconds. The test shapes use the live sampling interval, so a twelve-reading fall takes one minute. The five scheduled events run only when triggered.
- A null occupies its sampling slot. It contributes no measurement to a bar. A fifteen-minute bar records its first and last valid values, highest and lowest values, average, and counts of valid and missing readings. A run starting inside a quarter hour has a shorter first bar. The first warm-up bars, if requested, come from earlier high-frequency samples on five selected streams.
- The meter treats each rate reading in MCF per day as the average rate over its own sampling interval. It closes a quantity bar at 10 MCF and carries any excess forward. A missing rate adds no estimated quantity. A sequence number separates multiple crossings during one interval. The Beta windows on this clock count quantity bars. A 40-bar window can span more or less than ten hours.
- Pressure difference uses tubing minus casing. The five-minute average updates on the input clock. A paired value expires after three of its own intervals. A new null blocks use of an older value.
- The demo thresholds in rules.json are for learning only. A brief gap pauses entry and clearing. Once the state is active, the notification delay measures elapsed time since entry. A missing value cannot trigger a notification by itself. This gives the example's entry at 40 seconds, notification at 100 seconds and exit at 150 seconds. A planned shutdown closes quietly. Multiple silent inputs produce one lost-signal alert per device. The log stays local. No messages are sent and no equipment is controlled.
- A commit saves the readings, completed bars, calculations, timers, local notifications and restart position together. Reopening reconstructs incomplete time buckets from the last fifteen minutes. Corrections replay from the latest earlier daily checkpoint or the start of the run. Each UTC midnight expires raw readings older than seven days and minute summaries older than ninety days.

## B33 Attention Alarm

The worker evaluates B33 once per completed UTC 15-minute bar on each numeric input. The input is the bar’s last valid reading. An all-missing bar supplies a null. Quantity bars, status tags and the two existing fixed-limit rules keep their own behavior.

- Distance compares the last four closes (at least three present) to the prior seven days. Distance and RSI(21) each use their own trailing 30-day percentiles. The current value stays out of its reference distribution.
- Either arm can qualify on a move in either direction at the Workbench limit of 1.8. Two qualifying observations are required. A known false clears immediately. An unknown result pauses qualification. Thirteen equal closes spanning three hours veto the alarm.
- The JSON field `results.outputs.B33` stores the formula’s true, false or null result. The local alarm also checks signal status at bar close. A brief gap holds the prior state. Planned downtime, signal loss and a frozen signal suppress entry and quietly close an open alarm. Only transitions create `B33/<stream>` events. No external messages are sent.
- On first opening a pre-B33 live database the worker reconstructs the missing windows and result fields from saved bars in a transaction. Historical bars produce no retroactive events. Old daily checkpoints are upgraded when a correction needs them. As with any database upgrade, test on a copy if you need to keep the original unchanged.

The standard 48-bar startup sample is too short for a normal B33 baseline. Both arms typically have enough history at about 11 days, though RSI can qualify earlier. The audit reports `b33_checked` including warm-up, `b33_known_live` for non-null reference values after startup and `b33_mismatches` against the batch calculation. A short run with zero known B33 values only tests the warm-up path.

Read the latest result without starting another worker. `active` is the local alarm state and can stay true through an unknown reading. A missing row returns `None`. The existing history API and live event stream are unchanged.

```python
from live.store import Reader

with Reader("userdata/live.db") as reader:
    print(reader.attention("20003.F7"))
```

### Exercise entry and recovery without waiting 11 days

This example runs on a temporary database. It seeds 12 days for the five warm-up streams and simulates a 30-minute drop. Expect one entry at minute 30 and one exit at minute 90 for the hard-drop tag.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from live.bars import FIFTEEN
from live.worker import Worker

start = 1780272000000
with TemporaryDirectory() as tmp:
    with Worker(Path(tmp) / "demo.db", start) as worker:
        worker.prewarm(bars=12 * 96)
        worker.trigger("hard_drop", start, 2 * FIFTEEN)
        worker.tick(start + 6 * FIFTEEN)
        print([(e["kind"], (e["ts"] - start) // 60000) for e in worker.store.events()
               if e["rule"] == "B33/90001.BT_HARD_DROP"])
```

## Checking a live event

```python
from live.worker import Worker

with Worker("userdata/event-demo.db", start_ms=1780271940000) as worker:
    if worker.until_ms == worker.start_ms:
        worker.prewarm()
        worker.trigger("v_snap", worker.start_ms + 5000, 135000)
    worker.tick(worker.start_ms + 600000)
    report = worker.audit()
    print(report["events"])
    print(report["bad_bars"], report["bad_results"])
```

The standard lost-signal limit is 45 minutes and the frozen-signal limit is 3 hours. A fresh quick test uses 15 seconds and 30 seconds respectively. The stored choice is retained on restart.

The local queue and checkpoint mirror have matching draft adapters for Redpanda and Redis. The drafts take clients supplied by the caller. Their tests use local doubles. Neither service is required for this run.

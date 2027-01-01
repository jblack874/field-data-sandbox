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

# Synthetic live worker

The normal launcher runs this worker and the server together. For an isolated worker check from the repo root, use this command.

```powershell
.\.venv\Scripts\python.exe -m live.check_worker
```

It creates a temporary SQLite file, runs nine synthetic hours in one-minute batches, replays the first hour twice and reopens the worker every 90 minutes. It compares the completed bars to the raw readings and the incremental outputs to the batch library. The temporary file goes away after the report. Peak memory is blank where Python's resource module is unavailable. This check does not run the web server or exercise laptop sleep.

## How a reading moves

- The generator uses a shared UTC clock. The start time is included and the end time is excluded. The 508 field streams run every 2, 5 or 30 seconds. The 14 bench streams run every 5 seconds. The test shapes use the live sampling interval, so a twelve-reading fall takes one minute. The five scheduled events run only when triggered.
- A null occupies its sampling slot. It contributes no measurement to a bar. A fifteen-minute bar records its first and last valid values, highest and lowest values, average, and counts of valid and missing readings. A run starting inside a quarter hour has a shorter first bar. Five streams keep their full-sample warm-up for the original calculations. B33 uses the additional history described below.
- The meter treats each rate reading in MCF per day as the average rate over its own sampling interval. It closes a quantity bar at 10 MCF and carries any excess forward. A missing rate adds no estimated quantity. A sequence number separates multiple crossings during one interval. The Beta windows on this clock count quantity bars. A 40-bar window can span more or less than ten hours.
- Pressure difference uses tubing minus casing. The five-minute average updates on the input clock. A paired value expires after three of its own intervals. A new null blocks use of an older value.
- The only fixed-limit rule, `test_drop`, exercises timers and notifications on the test bench. Field pressures and their calculated difference have no fixed alarm limit. A brief gap pauses entry and clearing. Once the state is active, the notification delay measures elapsed time since entry. A missing value cannot trigger a notification by itself. A planned shutdown closes quietly. Multiple silent inputs produce one lost-signal alert per device. The log stays local. No messages are sent and no equipment is controlled.
- A commit saves the readings, completed bars, calculations, timers, local notifications and restart position together. Reopening reconstructs incomplete time buckets from the last fifteen minutes. Corrections replay from the latest earlier daily checkpoint or the start of the run. Each UTC midnight expires raw readings older than seven days and minute summaries older than ninety days.

## B33 Attention Alarm

The worker evaluates B33 once per completed UTC 15-minute bar on each numeric input. The input is the bar’s last valid reading. An all-missing bar supplies a null. The 374 numeric field inputs include tubing and casing pressure. The same formula can run on the 13 numeric bench inputs. Status tags, quantity bars and the five-minute calculated pressure difference have no separate B33 clock.

- B31 Distance takes the mean of the latest four closes (at least three present), subtracts the prior seven-day median and divides by half the P84–P16 range. This is the batch formula’s robust estimate of normal variation. B33 then scales Distance and RSI(21) separately against their own prior 30-day medians and their P05 or P95 tails. Neither the current reading nor another stream sets a reference range.
- Either arm can qualify on a move in either direction at the Workbench limit of 1.8. Two qualifying observations are required. A known false clears immediately. An unknown result pauses qualification. Thirteen equal closes spanning three hours veto the alarm.
- The JSON field `results.outputs.B33` stores the formula’s true, false or null result. The local alarm also checks signal status at bar close. A brief gap holds the prior state. Planned downtime, signal loss and a frozen signal suppress entry and quietly close an open alarm. Only transitions create `B33/<stream>` events. No external messages are sent.
### Startup and recovery

The launcher, standalone worker and overnight check call `Worker.prewarm()`. On first use, B33 starts each numeric field input with 3,552 completed quarter hours (seven days for Distance plus thirty for its reference range). The last historical bar ends at the UTC quarter boundary at or before startup. The current partial quarter belongs to the live worker.

The generator calculates just the last scheduled value in each earlier quarter from the same synthetic source as the live feed. It stores the closes in `b33_history`, separate from raw samples and from the Workbench replay file. For the two pressure inputs with full warm-up readings, stored bars supply the overlapping slots once. The other live calculations keep their original inputs. Bench tags with injected gaps use full-sample bars. Code importing its own readings can omit `prewarm()` to start with empty windows.

The first launch on an older live database adds the missing history and rebuilds B33 from the saved bars. It never sends historical alerts. Old daily snapshots upgrade on correction. Test on a copy to preserve the original database. Later starts restore the rolling windows, the pending hold and active alarms from checkpoints.

The audit prepends the saved closes only to the batch B33 calculation. It reports `b33_checked` (including full-sample warm-up), `b33_known_live` (non-null reference values after startup), `b33_field_streams_known` (seeded streams with a known live result) and `b33_mismatches`. The nine-hour worker check requires known results on every numeric field input.

Read the latest result without starting another worker. `active` is the local alarm state and can stay true through an unknown reading. A missing row returns `None`. The existing history API and live event stream are unchanged.

```python
from live.store import Reader

with Reader("userdata/live.db") as reader:
    print(reader.attention("20003.F7"))
```

### Exercise entry and recovery on a bench tag

This example runs on a temporary database. It requests 12 days of full-sample bars for the five warm-up streams and simulates a 30-minute drop. Expect one entry at minute 30 and one exit at minute 90 for the hard-drop tag.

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

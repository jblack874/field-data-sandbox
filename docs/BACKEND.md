# Beta backend guide

This is a local, synthetic demonstration. It can display a state and record a notification in the local database. It has no link to a controller and sends no messages.

## What runs where

| Area | Owner in the code | Purpose |
|---|---|---|
| Sample history | make_sample.py and app.py | Preserve existing CSVs. Make seven days only for an empty folder. |
| Tag lookup | calc/data.py and calc/testbench.py | Map a well to its meter, controller, shared compressor and device 90001. Preserve empty slots. |
| Formula editor | calc/engine.py and calc/library.py | Walk checked operations on the syntax tree. Mine accepts one X expression and stores it in userdata/workbench.db. |
| Published examples | calc/templates.py, calc/beta.py, calc/beta_more.py | Keep shipped definitions and demos distinct from the person's own work. Card Python and SQL are for reading and copying. The service never executes card text. |
| Historical tables | db/load.py and db/store.py | Store the quarter-hour bars in userdata/beta.db. SQLite reads named, checked-in queries through a read-only connection. |
| Live simulation | live/worker.py and live/store.py | Record the current clock, input slots, bars, seven incremental calculations and state transitions together in userdata/live.db. Only live/store.py opens this database. |
| HTTP | calc/api.py, calc/routes.py and live/web.py | Enforce the existing token. Serve series, preview, examples, catalog queries, health and both feed modes. |
| Walk-away test | overnight.py | Run a new time-stamped live database per test, with controlled triggers, restarts, reconnections and hourly reports. |

## Reading the results

- **A blank can be correct.** The 30-day rarity measure needs at least 1,440 valid band values. The seven-day sample cannot supply them. B08, B11, B29 and B30 can be blank. The tooltip pictures have a longer hidden prefix.
- **A result can be true without an alarm.** B11 reports an unusual sustained band. It does not require negative speed. The historical table suppresses attention during the paired planned stop. Live rules separately close quietly on planned downtime.
- **Two time labels can describe one bar.** The chart uses the slot start and card SQL uses its close. A history query takes a half-open period. A card takes inclusive close times.
- **Single and multi-stream results use different calls.** Apply accepts one tag. Use preview for pair divergence or breadth. B28 uses tubing and casing. B29 counts the distinct available numeric tags, including shared compressor streams. Both are stored on the tubing grid.
- **Three stores have different lifetimes.** Preserve workbench.db for saved work. Keep old database files together with their matching WAL and SHM files when stopped. Only use a fresh history database for this schema. A fresh overnight run never resumes an older test.
- **The full history and the current feed are independent.** Calculated cards and historical attention use the loaded history. Worker observations do not silently replace historical source rows. The two sources are seeded differently. See LEARN.md for a measured example.

## Reproducing and extending

Run `python -m calc.bench_report` to recreate the deterministic matrix and shape table, `python -m db.benchmark` to time temporary databases, and `python -m live.check_worker` for worker-only replay. Use DEFAULT_SQL.md when preparing the optional 53 single-stream Default results. See CONTRACT.md and API.md for page integration.

Keep formula B18 unassigned until Joe supplies it. The page should use published IDs, without inferring missing definitions. Joe reviews any move to Default. Mine is a local saved pack and does not publish code or open pull requests. Do not transplant these thresholds into a field alarm system.

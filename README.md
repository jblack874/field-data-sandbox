# Field Data Sandbox

**A practice SCADA platform that runs on your laptop: synthetic oil and gas data, an API, live-style charts, and a library of formulas you can put on any stream.**

It serves 90 days of made-up history for 25 wells through an API shaped like zdSCADA's three documented calls. On top of that sit a trend dashboard, a Workbench for writing calculations and alarm states, hidden faults, and a detector to test an engine against.

All field data is synthetic. The Finance streams use real prices that you save on your own computer. This project is not affiliated with or connected to zdSCADA. Never put real company data or credentials in it.

![Workbench](docs/images/workbench.png)

| | |
|---|---:|
| Devices: 25 sales meters, 25 rodlift controllers, 3 compressors | 53 |
| Data streams, plus 17 test streams with known shapes | 508 |
| Functions in the calculation language | 99 |
| Ready-made formulas: Default 200, Beta 37 | 237 |
| Automatic checks | 831 |

**Jump to:** [Where it stands](#where-it-stands-1-january-2027) · [Run it](#run-it-windows) · [Default and Beta libraries](#two-formula-libraries) · [What's next](#whats-next) · [Workbench guide](docs/WORKBENCH.md) · [Status](#status) · [Back up and restore](#back-up-and-restore)

## Where it stands (1 January 2027)

Last tested version: `main` after pull requests #12, #14 and #15. It passed 831 tests on Python 3.14 and 45 page tests, most of them in a real browser, on Linux. Windows has run everything up to #11, with real stock prices.

| Works | Not done yet |
|---|---|
| Any of 508 field streams or 6 stocks on one chart, with a formula put on it from a menu | Formulas do not run on live readings on the page yet. **Live now** shows the readings |
| [Calculated streams](#calculated-streams): a saved result that a second formula can run on, up to 12 deep. **Save as stream** is under ⚙ on any formula, and in the builder | A full nine-hour night on Windows with the alarm warmed up |
| Building, saving and editing your own formulas, each with a tooltip and its code in four forms. Formulas on two streams ask for the second one | Texts, hosting and real field data |
| A synthetic live feed every 2 to 30 seconds. The [live worker](live/README.md#b33-attention-alarm) records the Attention Alarm | |
| Saved stock prices as [Finance streams](#finance-streams) | |

**Known weak spots**
- If the server restarts while you switch between Operations and Finance, the code panel can keep the other side's code. Reload the page, then press **New**. A fix is next.
- **Add to code** on Finance writes `X = TP`. Change `TP` to a ticker.
- Limits in standard deviations learn a lasting change as the new normal. A 15 psi drop that never comes back stays flagged for about a day.
- The Attention Alarm misses faults on streams that swing with the time of day, such as coolant temperature.
- The default wells were generated one stream at a time. Use the [linked wells](#linked-wells) to check partial derivatives against known slopes across all 25 wells.

**Next, in order:** real cases on wells and stocks, formula results on live readings, tune the alerts in standard deviations per stream, a 24-hour live run, then decide on paid hosting.

## Two formula libraries

| | Default | Beta |
|---|---|---|
| What it holds | 200 engineering formulas: pressure, flow, compression, rod lift, statistics, data quality | Momentum formulas: how hard a stream is moving, and how unusual that is for that one asset |
| State | **Works.** Press **ƒ** on any stream in the Workbench | **Works on synthetic data.** Same **ƒ** menu, **Beta** tab. 37 formulas, B18 is held open |
| Rule | Changes only after review | Formulas get tested here first. **One moves to Default only after Joe has checked it on both an Operations stream and a Finance stream** |

### First Beta formulas

| Id | Formula | What it tells you |
|---|---|---|
| B01, B02 | Fast RSI, Slow RSI | Share of recent moves that were upward, over a short and a longer run |
| B03 | Rolling Delta RSI | Recent movement breaking away from the longer run |
| B04 | Resistance Band | The same delta, with a pull that stiffens near the limits so a pinned signal keeps counting |
| B05 | Kalman Speed | Direction and speed, counted in the asset's own normal moves |
| B06 | Band Times Speed | A hard move that is also fast |
| B07 | Move Size | One change against what is normal for that asset |
| B08 | Band Rarity | How rare this is for this asset: 500 means one reading in 500 |
| B09 | Fade Check | The delta still reads down while the speed has turned up |
| B10 | Frozen Signal | Readings keep arriving but the value never changes |
| B11 | Needs Attention | The older rule: rare for this asset, lasting 30 minutes, with a live sensor |
| B31 | Distance | How far a stream sits from its own 7-day normal |
| B32 | Rolling Delta 14/96 | The rolling delta at its best tested setting, kept to compare |
| B33 | Attention Alarm | The rule in use: Distance or Slow RSI well past the usual range for this asset, with a live sensor |
| B34, B35 | Pseudo-RSI, Room to Rise | A 0 to 100 position that gets harder to move near its ends, and how much room is left |
| B36, B37 | Partial Derivative, How Much Is Explained | How far one stream moves for each unit another moves, and whether that link is strong enough to trust |
| B38 | Leftover | The part of a stream's move that the other stream does not explain |

Each one opens in the same tooltip as the Default formulas and draws on a synthetic stream straight away. The tooltip shows what high and low mean, when it misleads, and a code card with the formula, standalone Python, the endpoint call and the SQL. B12 to B38 are listed in the library. Formulas that rank against 30 days of history stay blank on the 7-day sample.

**They say "unusual", not "wrong".** They have been tested on synthetic data and on daily stock prices. They have not been tested on real field data, and no detection accuracy is claimed.

## Calculated streams

Save any result under a name and it becomes a stream. Other formulas, the builder and other calculated streams can all run on it, as many layers deep as you like, up to 12.

```python
# saved as TP_LEFTOVER
output("Leftover", leftover(TP, CP, given=Q))

# saved as LEFTOVER_RSI, and it runs on the stream above
output("Pseudo-RSI", pseudo_rsi(TP_LEFTOVER, 14))
```

Only the code is stored, so a stream follows the well on screen, and changing one changes everything built on it. A stream cannot use its own result, and one that others depend on cannot be deleted. It works on field streams and on stock prices, and each side keeps its own. The server side works. The button and the group in the streams list come next.

## What's next

| Step | State |
|---|---|
| Page: stream switches, a formula dropdown on each stream, a formula builder in a side panel | Works |
| Beta library with code cards, test streams with known shapes, tables and queries | Works on synthetic data |
| Live synthetic data every 2 to 30 seconds | **Live now** in the Workbench draws it as it arrives |
| Alarms that send a text | Planned |
| Public hosting | Planned |
| Paid data connections | Planned |

The design is in the [next iteration plan](docs/NEXT_ITERATION_PLAN.md) (draft): [decisions](docs/NEXT_ITERATION_PLAN.md#1-decisions-to-make) · [library set](docs/NEXT_ITERATION_PLAN.md#8-library-set) · [build steps](docs/NEXT_ITERATION_PLAN.md#9-build-steps).

There is no public site yet. It runs on your own computer.

## Finance streams

Switch the streams list from **Operations** to **Finance** to put the same formulas, chart and builder on real closing prices for NVDA, MSFT, AMZN, TSLA, XOM and SPY. Save the prices on your own computer first:

```powershell
.\.venv\Scripts\python.exe -m pip install yfinance==1.9.0
.\.venv\Scripts\python.exe fetch_prices.py
```

- **What it saves:** hourly bars for about two years and daily bars since 2016, adjusted for splits and dividends, in `market_data/`. Git ignores that folder. Prices never go to GitHub.
- **Run it again** to add new bars. Older bars are kept, and rescaled if a split or dividend has moved them.
- **Bars, not days.** Closed hours are taken out, so one bar takes the place of one 15-minute step. A window written `"7d"` covers 672 bars, and the page shows it that way.
- **Check by eye.** The script prints NVDA's move on 25 May 2023, 10 June 2024 and 27 January 2025 when it finishes.

The data comes from Yahoo through yfinance and is for personal use. Nothing here is trading advice.

## Run it (Windows)
1. Install Python 3.11 or later.
2. Copy this folder to a local drive, outside any synced folder.
3. Double-click `run.bat`, then open http://127.0.0.1:8000. User `demo`, password `demo`, company `000`.
4. For the Beta library with its history, live feed and test streams, run `.venv\Scripts\python.exe -X utf8 start_beta.py` instead and open the address it prints. Add `--port 8002` if 8001 is taken.
5. To check everything, leave it running and run `.venv\Scripts\python.exe smoke_test.py` in a second window, with the same `--port`.

The first run writes 7 days of clean sample data. API docs are at `/docs`.

## Linked wells

For a separate 90-day history, run these commands from the project folder in PowerShell. Port 8002 leaves 8001 free for the regular Beta.

```powershell
.\.venv\Scripts\python.exe gen_linked.py
.\.venv\Scripts\python.exe -X utf8 start_beta.py --linked --port 8002
```

Open http://127.0.0.1:8002/workbench once **Ready** appears. The first build can take several minutes and uses about 2 GB for SQLite. The generator writes 53 CSVs in `data_linked/`, each with 8,640 quarter-hour readings from June 1 through August 29, 2026. Linked mode keeps history (`beta.db`), live checkpoints and saved work in `userdata_linked/`. The live simulator still generates its own feed. Omit `--linked` to use the usual folders. To regenerate, stop the linked server, run `gen_linked.py --replace` and restart it.

**Try the open fault.** Select well 3, show the full history and run this in Code. Zoom to July 17 at 20:00 through July 18 at 08:00 (Central). Tubing pressure drops by 8.5 psi for those 48 readings but stays within the previous week's middle 90% of readings. Compare the two Distance lines at a magnitude of 3.

```python
output("Casing slope", partial(TP, CP, given=Q))
output("Explained percent", explained(TP, CP, given=Q))
output("Raw Distance", distance(TP, "7d"))
output("Leftover Distance", distance(leftover(TP, CP, given=Q), "7d"))
```

**Check the slopes.** [The open model](config/linked_wells.json) gives the seed, fault, coefficients and share of hourly changes each pair should explain. A zero `slug_hours` means steady. Other values give the approximate slug period. Each output has its own noise.

| Output | First driver | Second driver |
|---|---|---|
| Tubing pressure (psi) | Casing pressure (psi) | Flow (MCF/day) |
| Motor current (A) | Peak rod load (lbf) | Pump speed (strokes/min) |
| Discharge temperature (°F) | Compression ratio `(DIS + 14.7) / (SUC + 14.7)` | Daily sine wave peaking at 15:00 |

The three compressors serve wells 1–8, 9–17 and 18–25. Each coefficient is in output units per driver unit. Let `phase = 2π × (elapsed_days + phase_days) / drift_days`. Multiply the first coefficient by `1 + drift_fraction × sin(phase)` and the second by `1 + drift_fraction × cos(phase)`. The default drift is ±3.5% over 72 days.

Run `python -m pytest -q -s tests/test_linked_wells.py` to score a fresh temporary set. It compares each rolling seven-day partial on hourly changes to that bar's slope, then takes the median absolute percentage error after warm-up. At least 20 wells must be within 10% on all four well coefficients. The test also checks the shared compressors and the fault.

## Make 90 days of data with hidden faults
1. Run `.venv\Scripts\python gen_data.py`. It writes `data/` and `answer_key/`.
2. Run `.venv\Scripts\python validate_data.py`. It should print PASS.

Keep `answer_key/` away from your engine and from any AI helping you tune it until you score a run.

## Workbench
Write a calculation in the browser, see it drawn with the measurements it uses, and see the state it gives at every reading. Open **Workbench** at the top of the page. [docs/WORKBENCH.md](docs/WORKBENCH.md) has a tutorial, the language and what is not built yet.

## Status
| Part | State |
|---|---|
| API server | Works: the three zdSCADA calls, alert routes, trouble mode |
| Dashboard | Works. Alerts appear once a detector run is in `results/` |
| Workbench | Works: calculations, 200 formulas, states on the chart, alarms, replay, compare, revisions |
| Beta momentum library | Works on synthetic data. Accuracy not claimed |
| Live synthetic feed and overnight run | Works in short runs, and shows under **Live now**. Nine hours on Windows not run yet |
| Texts, hosting, TimescaleDB, Redis, Redpanda | Planned or untested drafts |
| Synthetic data | Works |
| Baseline detector and engine adapter | Works on data the puller has stored |
| Data puller | Works |
| Oracle loader | Tested against a stand-in only, never on a real Oracle database |
| Scoring | Works. Needs `answer_key/` from `gen_data.py` and a detector run |

## Run the whole chain
Keep the server running and open a second window in this folder. Start each line with `.venv\Scripts\` in front of `python`.

1. `python -m connector pull --channel sv --start "2026-06-01 00:00:00" --end "2026-08-30 00:00:00"` takes about 2 minutes. Run it again any time; it skips what it already has.
2. `python -m detectors run --method baseline --run baseline`, then refresh the page to see its alerts.
3. `python -m scoring score --run baseline`

If you make new data with `gen_data.py`, delete the `store/` folder before pulling. Otherwise the puller sees those dates as done and keeps the old data.

Other puller commands: `quality --channel sv`, `clocks` (pull the hourly channel first; good to about 10 minutes), `status`, and `load-oracle --channel sv`. For Oracle, run `connector/sql/tables.sql` once, `pip install oracledb`, and set `ORACLE_USER`, `ORACLE_PASSWORD` and `ORACLE_DSN`. `connector/sql/checks.sql` checks what was loaded.

To pull from another server, set `API_BASE_URL`, `API_USER`, `API_PASS` and `API_COMPANY`.

For your own engine, set `ENGINE_CMD` and use `--method engine`; `detectors/example_engine.py` shows the file format.

Score a run: `python -m scoring score --run baseline`. It prints totals and writes a report without giving away where the faults are; `--reveal` lists them. Compare two runs with `python -m scoring compare --runs baseline,engine1`. Every use of the key is logged, and after 10 it suggests fresh data.

Tests: `.venv\Scripts\python -m pytest`

## Files
| Path | Purpose |
|---|---|
| `app.py` | API and web server |
| `static/index.html` | Trends page |
| `static/workbench.*`, `calc/` | Workbench page and its calculation engine |
| `workbench_client.py` | Reads saved calculations into pandas |
| `start_beta.py`, `smoke_test.py`, `audit.py` | Start everything, and two ways to check it |
| `overnight.py` | Long unattended run with a report |
| `calc/beta*.py`, `calc/code_cards/` | Beta formulas and the code shown in their tooltips |
| `db/` | SQLite history, 18 named queries, and untested drafts for other databases |
| `live/` | Synthetic live readings, 15-minute bars, alarms and restarts |
| `static/page-*.js` | Streams list, formula menu, builder, tooltips and live mode. See [docs/FRONTEND.md](docs/FRONTEND.md) |
| `userdata/` | `workbench.db` holds your saved formulas, calculations and layouts. The other files are rebuilt when missing |
| `config/devices.json` | 53 devices and their RTU clock offsets |
| `config/tags.json`, `config/testbench.json` | 30 tags: 22 numeric, 8 status or alarm. Then the 17 test streams |
| `data/` | One CSV per device |
| `answer_key/` | Fault labels, never served |
| `client_example.py` | Smallest working API pull |
| `make_sample.py`, `validate_data.py` | Sample data, data checks |
| `fetch_prices.py`, `market_data/` | Saves prices for the Finance streams. The folder is never committed |
| `gen_data.py` | 90 days of data with hidden faults |
| `detectors/` | Baseline detector, settings and engine adapter |
| `scoring/` | Scores runs against the hidden answer key |
| `connector/` | Data puller, reports and optional Oracle loader |
| `tests/`, `connector/tests/`, `detectors/tests/`, `scoring/tests/` | Tests for each part, and one for the whole chain |
| `STRUCTURE.md` | Folder layout and what never gets committed |

## Back up and restore
The code is safe on GitHub. Your `data/` and your saved formulas are only on your computer. Stop the server first, then run this in PowerShell:

```powershell
cd $HOME\field-data-sandbox
$to = "$HOME\Backups\field-data-sandbox-$(Get-Date -Format yyyy-MM-dd-HHmm)"
New-Item -ItemType Directory -Force $to | Out-Null
git bundle create "$to\code.bundle" --all
Compress-Archive -Path data -DestinationPath "$to\data.zip"
if (Test-Path userdata\workbench.db) { Copy-Item userdata\workbench.db* $to }
Get-ChildItem $to
```

To restore into a new folder, leaving the old one alone, put the backup folder's name on the first line:

```powershell
$from = "$HOME\Backups\field-data-sandbox-2027-01-01-1500"
$new = "$HOME\field-data-restored"
git clone "$from\code.bundle" $new --branch main
Expand-Archive "$from\data.zip" $new
New-Item -ItemType Directory -Force "$new\userdata" | Out-Null
if (Test-Path "$from\workbench.db") { Copy-Item "$from\workbench.db*" "$new\userdata" }
cd $new
& "$HOME\field-data-sandbox\.venv\Scripts\python.exe" -X utf8 start_beta.py --port 8003
```

`beta.db` and `live.db` are left out because they are large and get rebuilt. Copy the backup folder to a USB drive too, since a copy on the same laptop does not survive a dead laptop. Never put `data/`, `userdata/` or `answer_key/` on GitHub.

## Known guesses
The API doc does not cover these, so they are marked ASSUMED in `app.py`: error codes, token life, rate limits, row cap, and whether endDate is inclusive (here it is not). Averaging rules, group IDs, device type codes, empty-value handling and the hourly and daily field IDs are also guesses.

Settings are environment variables: `SANDBOX_USER`, `SANDBOX_PASS`, `SANDBOX_COMPANY`, `TOKEN_TTL_SEC`, `RATE_PER_MIN`, `MAX_ROWS`, `CONTRACT_HOUR` (default 9, start of the day for the daily channel only). For practice on a bad day: `LATENCY_MS`, `ERROR_RATE` (0 to 1), `TROUBLE_SEED`. Change the login before hosting it anywhere.

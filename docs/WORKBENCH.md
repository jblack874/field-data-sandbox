# Workbench

Write a calculation in the browser and see it on the chart with the measurements it uses. If the calculation decides a state such as NORMAL or CRITICAL, the chart is colored with that state at every reading, and clicking any time shows why.

Everything here is synthetic. Every limit is a demonstration value, not an operating limit. Alarms only inform; nothing in the workbench can control equipment.

![Workbench](images/workbench.png)

## Tutorial: your first pressure differential and state alarm

On the 7-day sample data.

1. Start the server, open the page, sign in, and click **Workbench**. A starter calculation is already in the editor. Click **New** to begin with a short one instead.
2. You now have `DP = TP - CP`: tubing pressure minus casing pressure. It is drawn as soon as you stop typing, with both sources behind it.
3. Add a rolling average and how far the pressure sits from it. Type this under the `DP` line:
   ```
   DP_FAST = rolling_avg(DP, "1h")
   DP_SLOW = rolling_avg(DP, "24h")
   DEV = abs(DP_FAST - DP_SLOW)
   output("DEV", DEV, unit="psi")
   ```
4. Now turn the deviation into a state. These lines go at the end:
   ```
   WATCH = hysteresis(DEV, enter=0.6, clear=0.4, enter_for="15m", clear_for="30m")
   CRIT = hysteresis(DEV, enter=1.7, clear=1.2, enter_for="30m", clear_for="30m")

   S = state(name="Pressure state", rules=[
       ("UNKNOWN", NOT is_valid(DEV)),
       ("CRITICAL", CRIT),
       ("WATCH", WATCH),
       ("NORMAL", True),
   ])
   output("State", S, type="state")
   overlay_state(S, style="background_and_ribbon")
   ```
   The background and the ribbon under the chart now show the state. Dashed lines are the limits that turn a level on, dotted lines are the ones that turn it off.
5. Move the pointer along the chart. The box shows every value, the state, how long it has lasted and the reason. Click to see each rule, its result and its timers.
6. Add an alarm: `alarm(name="Pressure differential", when=S == "CRITICAL", acknowledge=True)`. It appears under **Alarms**. Click one to zoom to it.
7. Give the calculation a name and press **Save**. Change `1.7` to `1.4`, then open **Compare** and pick revision 1 to see exactly where the two disagree.
8. Open **All wells** and run it. `TP` and `CP` switch to each well's own equipment. Click a row to open that well.
9. Press **Play as live** to replay the history. Nothing after the replay time is shown.

On 90-day data from `gen_data.py` the pressures move more. Limits near 4 and 3 for WATCH and 12 and 8 for CRITICAL suit it better. `gen_data.py` replaces the files in `data/`.

## The language

It reads like Python, but only a fixed list of features is allowed. There are no imports, loops, files or attributes, and the server never runs your text as Python.

| You write | Meaning |
|---|---|
| `DP = TP - CP` | Name a result. `+ - * / % **` work reading by reading |
| `FILL < 70 AND SPM > 0` | Conditions, with `AND`, `OR`, `NOT` |
| `IF(condition, a, b)` | Choose between two values |
| `"30m"`, `"6h"`, `"7d"`, `"4obs"` | A length of time, or a number of readings |
| `parameter("Limit", 25, unit="psi")` | A number you can change under the editor |
| `output("DP", DP, unit="psi")` | Publish a result to the chart, CSV and API |
| `def f(x): return x * 2` | Your own function |
| `tag("20001", "Tubing Pressure")` | One fixed device, whichever well is selected |
| `calc("Pressure watch", "DP")` | An output of another saved calculation, with its saved limits |

The **Functions** tab lists all 77 functions with an example each. The **Formula library** tab holds the 200 ready-made formulas; adding one puts editable code in the editor.

### Rules worth knowing
- **Grid.** Everything runs on 15-minute slots. A reading belongs to the slot it was stamped in, and the last valid one wins. Empty slots stay empty and are never filled in.
- **Missing is not false.** A condition on a missing reading is unknown. `false AND unknown` is false, `true OR unknown` is true, anything else stays unknown.
- **No looking ahead.** Every function uses only the current and earlier readings. That is why the replay equals what a live run would have shown.
- **Windows need data.** A rolling window is missing until 75% of it has readings. Change that with `min_coverage`.
- **States.** The first true rule wins, so put the most serious one first. If a more serious rule is unknown, the state is UNKNOWN instead of quietly showing NORMAL.
- **Persistence.** `"30m"` means the condition held at 0, 15 and 30 minutes: three readings. The state changes at the confirming reading and is not backdated.
- **Deadband.** Between the two limits a level keeps its last answer and its timers start over. A missing reading also starts them over, and never clears an active level or closes an alarm.
- **Units** follow the arithmetic, and mixing gauge with absolute pressure gives a warning. `unit=` in `output` only labels a result; it does not convert it.

### Three different ways to cut
| Want | Use | Changes the data? |
|---|---|---|
| Less time | The range buttons, the wheel or the slider | No |
| A fixed axis range | **Axes & lines**, From and To. Readings outside are marked with triangles at the edge | No |
| Fewer decimals in the value | `trunc(DP, 1)` or `round(DP, 1)` | Yes |

## Use it from Python
```python
from workbench_client import Workbench
wb = Workbench(base="http://127.0.0.1:8001")
df = wb.history("Pressure watch", well=3)
```
`states()` and `alarms()` return tables too. All routes are listed at `/docs`.

## Your saved work
Calculations, revisions, layouts and acknowledgments are in `userdata/workbench.db`. The folder is never committed, so back it up yourself: stop the server and copy it, or use **Back up all** on the **Saved** tab, which covers the current version of each calculation but not older revisions.

## What was built from the directive
The full request is in [ENGINEERING_WORKBENCH_DIRECTIVE.txt](ENGINEERING_WORKBENCH_DIRECTIVE.txt).

| Part | State | Checked by |
|---|---|---|
| Editor, errors on the line, completion, help | Built | Browser run |
| Expression engine, units, chaining, loop detection | Built | Tests |
| 77 functions, none looking ahead | Built | Each one rerun on shortened data |
| 200 formulas | Built | Each one compared, reading by reading, with a second evaluator that shares no code |
| States, hysteresis, persistence, priority | Built | Section 16 table, in tests and in the browser |
| State background, ribbons, limits, markers, badge, colored line, reasons | Built | Browser run |
| Up to 8 axes with side, range, log, flip, name | Built | Browser run |
| Replay, compare, all wells, alarms, layouts, CSV, revisions, export and import | Built | Tests and browser run |
| Python client | Built | Test |
| Development, Beta and Production stages with promotion and rollback | **Not built.** Loading and saving an old revision is the only rollback | |
| Sending a calculation to GitHub for review from the page | **Not built** | |
| State checkpoints and running only the newest readings | **Not built.** Every run recalculates all history, about 0.1 s for 90 days of one well | |
| Limit lines that move, such as a rolling baseline as a limit | **Partly.** They work in the calculation; only fixed limits are drawn. Publish a moving one with `output` to see it | |
| Marker for the first crossing before a state is confirmed | **Not built.** The timers in the click panel show it | |
| Shared or multi-user editing, separate logins | **Not built.** Everyone with the login shares one set | |

## Known limits
- The chart library loads from the internet, as on the Trends page. The editor is stored in the repo.
- One calculation may have up to 20,000 characters, 60 outputs, 12 chained levels and 20 seconds of run time.
- Compare says where two versions disagree. It does not say which is right, and it never uses the hidden answer key.

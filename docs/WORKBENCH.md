# Workbench

Switch streams on and off, put formulas on them, and build your own formulas out of steps. Or write a whole calculation as code. If the calculation decides a state such as NORMAL or CRITICAL, the chart is colored with that state at every reading, and clicking any time shows why.

Everything here is synthetic. Every limit is a demonstration value, not an operating limit. Alarms only inform; nothing in the workbench can control equipment.

![Streams and formulas](images/page-streams.png)

## Tutorial 1: a stream, a formula, and one of your own

1. Start the server, open the page, sign in, and click **Workbench**. Turn off **Calculation in the code panel** at the top of the streams list, so the chart only shows what you switch on.
2. Switch on **Tubing Pressure** and **Casing Pressure**. Both are in PSIG, so they share an axis. Switch on **Flow Rate**: it gets the other side. Switch on **Flow Temp**: a third unit opens a second lane under the first, lined up in time.
3. Press **ƒ** beside Tubing Pressure. Move down the list with the mouse or the arrow keys, and a card shows each formula before and after on your own well. Press **i** to keep a card open, and **Code** to see the code.
4. Pick **Rolling Z-Score**. It draws in a lane under the stream, and a tag for it appears under Tubing Pressure in the list. The tag has its own switch, settings (**⚙**) and remove (**×**).
5. Open **⚙** and change the time span to 30 days. On 7-day data the result goes blank and says why: "Needs 30 days of history. This file has 7 days." Put it back to 24h.
6. Press **Open in builder**. The panel shows the same formula as steps, with a sentence on top and the code below.
7. Press **+ Add a step** and pick **abs**. Add another and pick **> is above**, with the number 2. Add **hold_for**, set to 30 minutes. Each step has its own small picture, and the chart follows as you go.
8. Change a step and watch the code. Change the code and watch the steps. If you write something the steps cannot show, the panel says **Edited by hand**, keeps your code, and offers the way back.
9. Give it a name, open **Save to library**, write one line about it, and save. It is now under **Mine** in the ƒ list of every stream, on every well.

Turn on **Learn** at the top right for short labels on the chart itself. Everything you switch on comes back after a reload.

### Reading gaps
| You see | It means |
|---|---|
| A break with hatching | Brief gap: 45 minutes or less. A state strip keeps its last color, hatched |
| Gray | No signal for more than 45 minutes |
| Quiet blue tint | Expected down: the equipment says it is shut in or idle |
| Purple, "check the sensor" | Frozen: readings arrive but have not changed for 3 hours while the equipment runs |
| A single dot | One reading with a gap on both sides |

A compressor trip is not counted as expected. The 7-day sample has no gaps. The 90-day data has some: with the default seed, open well 5 for a frozen Tubing Pressure and well 18 for a lost signal, and press **All**.

## Finance: the same formulas on prices

1. Save prices once with `fetch_prices.py` (see the README). Until then, Finance shows the command to run.
2. Press **Finance** at the top of the streams list, and pick **Hourly** or **Daily** at the top of the page.
3. Switch on **NVDA**, press **ƒ**, and under **Beta** add Fast RSI, Slow RSI, Distance and Attention Alarm.
4. Windows are shown in bars. The axis, the hover box and the CSV show each bar's real New York date and time.
5. Save a formula to **Mine** here and it is in the ƒ list on Operations too. Each side remembers its own streams, code and layout.

**Distance on a stock:** it suits streams with a set point. A stock that keeps climbing can read high for months.

Hidden here because they need field tags: Pair Divergence, Breadth and All wells.

## Save a result as a stream, and use two streams at once

1. Under **Beta test bench**, press **ƒ** on **BT_SLUG_TP** and pick **Leftover** under **Beta**. It needs two streams, so the page asks for the second one. Pick **BT_SLUG_CP**.
2. You now see only the part of the tubing move that casing does not explain. The 11 psi drop on 5 December was hidden in the slugging before.
3. Press **⚙** on Leftover, then **Save as stream**, and call it `SLUG_LEFT`. It appears under **Calculated** and is switched on.
4. Press **ƒ** on **SLUG_LEFT** and add **Pseudo-RSI**. You can save that too, and keep building.

Finance works the same way. Try Leftover on **XOM** with **SPY**.

- **Hover** a calculated stream to see its measured inputs, the calculated streams it uses, and its code.
- **Edit** opens its code in the builder. **Save changes** updates everything built on it.
- **Delete** is refused while another stream or a saved calculation uses it. The message names which.
- The four built-in ones cannot be edited or deleted. Each side lists only its own, but a name can be used only once across both.

## Live now

1. Start the full Beta with `.\.venv\Scripts\python.exe -X utf8 start_beta.py` and open the address it prints.
2. Switch on a few streams, then press **Live now** beside **History**.
3. Each reading lands when the worker makes it: every 2, 5 or 30 seconds, depending on the stream. Hover to see each stream's own last reading and its time.
4. Pick how much to keep in view, from 2 minutes to 1 hour. **Hold the picture** stops it moving while readings keep arriving. **Catch up** goes back to now.

**Live now** and **Replay** are different. Replay steps through the history file, 15 minutes at a time. Live now shows only what the worker is making, in your laptop's own time. Formulas and calculated streams stay under **History** until the server sends their results on live readings.

## Tutorial 2: your first pressure differential and state alarm, in code

On the 7-day sample data.

1. Press **Code** at the top of the page and turn **Calculation in the code panel** on. A starter calculation is already in the editor. Click **New** to begin with a short one instead.
2. You now have `DP = TP - CP`: tubing pressure minus casing pressure. It is drawn as soon as you stop typing, with both sources behind it.
3. Add how far the pressure sits from its own normal, in standard deviations (SD). `distance` divides by this well's own SD over the last 7 days, taken from percentiles so one big event does not inflate it. Type this under the `DP` line:
   ```
   DP_SD = abs(distance(DP, "7d"))
   output("DP SD", DP_SD, unit="SD")
   ```
4. Now turn the deviation into a state. These lines go at the end:
   ```
   WATCH = hysteresis(DP_SD, enter=3, clear=2, enter_for="30m", clear_for="30m")
   CRIT = hysteresis(DP_SD, enter=5, clear=3, enter_for="30m", clear_for="30m")

   S = state(name="Pressure state", rules=[
       ("UNKNOWN", NOT is_valid(DP_SD)),
       ("CRITICAL", CRIT),
       ("WATCH", WATCH),
       ("NORMAL", True),
   ])
   output("State", S, type="state")
   overlay_state(S, style="background_and_ribbon")
   ```
   The background and the ribbon under the chart now show the state. The first 3.5 days read UNKNOWN, because `distance` needs half of its 7 days before it answers. The rest of the 7-day sample reads NORMAL. No well passes 2.1 SD, and WATCH needs 3.
5. To see the states change, set the first line to `DP = BT_STAIRS`. This is a test bench stream that steps down. The state goes NORMAL, WATCH, CRITICAL and back. It clears after about a day and a half while the pressure is still low: see the note below. Dashed lines are the limits that turn a level on, dotted lines are the ones that turn it off.
6. Move the pointer along the chart. The box shows every value, the state, how long it has lasted and the reason. Click to see each rule, its result and its timers.
7. Add an alarm: `alarm(name="Pressure differential", when=S == "CRITICAL", acknowledge=True)`. It appears under **Alarms**. Click one to zoom to it.
8. Give the calculation a name and press **Save**. Change `enter=5` to `enter=8`, then open **Compare** and pick revision 1 to see exactly where the two disagree.
9. Put the first line back to `DP = TP - CP`, open **All wells** and run it. `TP` and `CP` switch to each well's own equipment. Click a row to open that well.
10. Press **Replay** to step through the history. Nothing after the replay time is shown.

The starter calculation has a third level between the two: WARNING at 4 SD, clearing at 2.5. The limit boxes below its code also show what each limit is worth in psi on the well you have open.

**A level that stays changed becomes the new normal.** Once about a sixth of the 7 days sits at the new level, the SD widens and the alarm clears. On the test bench that takes one to one and a half days, even though the pressure never came back. NORMAL here means "like the last 7 days", not "back where it was".

**Formulas 161 to 168 and 177** have flat limits in the library. Put one on a stream and its limits start at that stream's own normal plus or minus 3 SD, from its last 7 days. Formulas 167 and 168 clear at 2 SD. Formula 177 starts at 3 SD of the hourly change in tubing minus casing. Edit them under **⚙**. Until you do, they follow the well you open.

On 90-day data from `gen_data.py` the same SD limits read NORMAL about 95% of the time, and UNKNOWN for the first 3.5 days. `gen_data.py` replaces the files in `data/`.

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

In the code panel, the **Functions** tab lists all 77 functions with an example each. The **Formula library** tab holds the 200 ready-made formulas; **Add to code** puts editable code in the editor, and **Draw it** puts the formula straight on a stream. Default, Beta and Mine are kept apart everywhere.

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
| Less time | The range buttons, the wheel or the slider. When the chart is taller than its panel the wheel scrolls, and Ctrl with the wheel zooms | No |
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
Formulas saved under **Mine** stay in this browser until the server can store them, then move there by themselves the next time the page opens. Until then, clearing the browser's data removes them.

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
| Axes with lane, side, range, log, flip, name | Built. Two units to a lane, then a new lane opens | Browser tests |
| Streams list, formula dropdown, builder, cards, Learn | Built | Browser tests |
| Live now | **Works** on the real local worker, in short runs on Linux | Browser tests with the real worker |
| Replay feed, service strip, Beta library, test bench streams | **Works** on the real backend | Browser tests |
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
- The page's browser tests need Playwright: `pip install playwright`, then `playwright install chromium`. Without it they are skipped.
- Compare says where two versions disagree. It does not say which is right, and it never uses the hidden answer key.

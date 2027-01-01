# The page, from the inside

Plain JavaScript and ECharts. No build step: change a file, refresh the browser.

| File | Holds |
|---|---|
| `static/workbench.html` | The empty boxes the scripts fill |
| `static/workbench.js` | Sign-in, the code editor, the chart, replay, saved work |
| `static/page-finance.js` | The Operations and Finance switch, and what Finance hides |
| `static/page-streams.js` | Streams list, ƒ dropdown, formulas on streams, signal words |
| `static/page-builder.js` | The builder panel and the Mine library |
| `static/page-lang.js` | Turns steps into code and code into steps. Runs nothing |
| `static/page-tips.js` | Tooltip cards, the key under the chart, Learn labels |
| `static/page-calc.js` | Calculated streams: save, edit, delete. The second stream for a formula on two |
| `static/page-live.js` | Live feed and service strip |
| `static/page.css`, `workbench.css` | Looks. All colors are named at the top of `workbench.css` |

The `page-*.js` files load first and wait in a list. `workbench.js` loads last, hands each one the same toolbox (`WB`), and calls their hooks: `enter` after sign-in, `ran` after each calculation, `draw` after each drawing. `S` is the one object that remembers everything: the well, what is on, the view.

## Follow one reading

Tubing pressure on well 3, one 15-minute slot, from the server's reply to a pixel.

| # | Where | What happens to the reading |
|---|---|---|
| 1 | `app.py`, `load()` | It is a row in `data/20003.csv`, column `F7`. Device 20003 is the rodlift controller on well 3 |
| 2 | `calc/data.py`, `WellData.stream()` | Its time is rounded down to a 15-minute slot, and the value goes in a list at that slot's position. An empty slot stays empty |
| 3 | `calc/api.py`, `series()` | `GET /sandbox/series?well=3&tags=TP` replies `{start, step, count, series: {TP: {kind, unit, values}}}`. Times are not sent, because slot `i` is always `start + i × step`. Empty is `null` |
| 4 | `page-streams.js`, `preload()` | After the first drawing, the page fetches every stream of the well in the background and keeps each list in `S.raw`. So the reading is `S.raw.TP.values[i]` |
| 5 | `page-streams.js`, `setStream()` | You press the switch. The stream goes in `S.series` as `tag:TP`. If the lists have not arrived yet, `loadRaw()` in `workbench.js` fetches this one first |
| 6 | `workbench.js`, `addSeries()` and `axisFor()` | It gets a color and an axis. Same unit: same axis. New unit: the first lane with room, or a new lane |
| 7 | `workbench.js`, `buildRows()` | The chart is planned as a stack of rows: stream lanes, each stream's formulas under it, then strips |
| 8 | `workbench.js`, `pointsIn()` | The slots inside the view become pairs, `[time, value]`. Every one of them. Nothing is thinned |
| 9 | `workbench.js`, `draw()` | The pairs go to ECharts in one `chart.setOption(...)` call, with `connectNulls: false` so a gap stays a gap |
| 10 | ECharts | It works out the axis range, turns the pair into x and y, and paints the line on the canvas |

On the way, two things look at the same reading:

- **Signal status.** `loadSignals()` in `page-streams.js` asks the server to sort every slot into LIVE, BRIEF_GAP, NO_SIGNAL, EXPECTED_DOWN or FROZEN. `signalBands()` in `workbench.js` draws the bands behind the line.
- **A formula.** `runItem()` in `page-streams.js` sends the formula with `X = TP` to the server, which does the math and returns another list of the same length. That list goes through steps 7 to 10 in its own lane. The page never does the math itself.

**To see it happen:** open the browser's developer tools (F12), **Network**, and pick another well. Click the `series` line to see the reply in step 3.

## When the backend is older or newer

The page asks for what it needs and falls back when it is not there. No `library` field means every formula is Default. No `signal_status` means the same rules are sent in today's language. A 404 from `/formulas/{id}/apply` means the page fills in `X = …` and calls `preview`. No `/stream` means **Play as live** replays the file. No `/health` hides the strip.

In live mode the feed decides how far the chart is revealed, and its values are drawn as they arrive. Formula results were worked out from the same file when the page opened. They match a true live run because no function looks ahead, and only because the feed replays that same file. A feed of data the server has not stored yet will need the results sent too.

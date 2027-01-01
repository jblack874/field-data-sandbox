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
| `static/page-live.js` | Replay over the server feed, and the service strip |
| `static/page-now.js` | Live now: the worker's readings as they arrive |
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

The page asks for what it needs and falls back when it is not there. No `library` field means every formula is Default. No `signal_status` means the same rules are sent in today's language. A 404 from `/formulas/{id}/apply` means the page fills in `X = …` and calls `preview`. No `/stream` means **Replay** steps through the file. No `/health` hides the strip.

In **Replay** the feed decides how far the chart is revealed, and its values are drawn as they arrive. Formula results were worked out from the same file when the page opened. They match a true live run because no function looks ahead, and only because the feed replays that same file.

## Live now

`static/page-now.js` reads `GET /stream?mode=worker`. It draws the worker's readings at their own times on a moving window. It shares nothing with Replay, and the page never has both on.

- It asks for up to 44 streams of the open well on one connection, the switched-on ones first. A stream the server refuses is dropped and the rest are asked for again.
- It sends a `Last-Event-ID` as old as the window, so the window fills with what the worker already has. After a break it resumes from the last reading.
- A silence longer than three of a stream's usual steps breaks its line. Nothing is drawn across it.
- **Late** means no reading for 10 seconds, and **Stopped** means none for a minute. A 503 shows how to start the worker.
- No formula runs in the browser, so formulas and calculated streams are not drawn here.

### Contract change, for the backend: formula results on live readings

Needed before a formula can be drawn under Live now. Nothing here is built yet.

1. Accept `results=B33:TP,B31:CP` on `GET /stream?mode=worker`, as formula and stream pairs.
2. Send `event: result` with `{"time": <bar close, UTC ms>, "formula": "B33", "stream": "TP", "value": true, "state": "ACTIVE", "why": "..."}` once for each finished 15-minute bar. `value` is null while it warms up.
3. Send the results already stored inside the requested window first, in time order with the readings.
4. Give a `result` the same `id` rule as a reading at that time, so `Last-Event-ID` never skips one.
5. In `hello`, list the pairs that will be sent and the 15-minute step, so the page can say which formulas are live.

The worker in pull request 9 already saves B33 for each bar and offers it through `Reader.attention(stream)`, so B33 can come first. Results arrive every 15 minutes, while readings arrive every 2 to 30 seconds. The page will draw them in a lane of their own and say so.

# What the page expects from the backend

## Shared contract, version 2

ChatGPT builds the backend and a Claude chat builds the page, at the same time, to this one agreement. If something here turns out to be wrong, do not quietly change it: write a **Contract change** note saying what and why, and Joe will carry it across.

### Who owns which files

| Backend (ChatGPT) | Page (Claude) |
|---|---|
| `app.py`, `calc/`, `db/`, `live/`, `connector/` | `static/` |
| `tests/` except `tests/test_page_*.py` | `tests/test_page_*.py` |
| `docs/CONTRACT.md` (a copy of this section), `docs/BACKEND.md` | `docs/WORKBENCH.md`, `docs/FRONTEND.md` |

Neither side edits the other's files. Claude puts ChatGPT's work on the branch `beta/library`, and the page work goes on `beta/page`. Both become draft pull requests. Joe merges. Backend first.

### Already on main, and not changing

All routes start with `/sandbox`, need `?companyId=000` and an `Authorization: Bearer <token>` header from `POST /zdapi/auth/login`.

| Route | Gives |
|---|---|
| `GET /workbench` | 30 tags with names, units and kinds; derived names; 25 wells |
| `GET /series?well=3&tags=TP,CP` | `{start, step, count, series: {TP: {kind, unit, values}}}` |
| `POST /calculations/preview` `{source, params, well, name}` | `{ok, errors, milliseconds, outputs, states, overlays, alarms, parameters, sources, warnings}` |
| `GET /functions`, `GET /formulas` | The function and formula lists |
| `/calculations…`, `/layouts` | Saved calculations with revisions, and saved layouts |

Times are milliseconds. The grid is 15 minutes. `null` always means no reading, never zero.

### Added by the backend

**1. `GET /functions`**: every function also has `library` (`Default` or `Beta`), and every entry in `params` has `default` (null when required) and `kind` (`num`, `cond`, `any`, `span`, `number`, `text`).

**2. `GET /formulas`**: every formula also has:

| Field | Meaning |
|---|---|
| `library` | `Default` (the 200 on main), `Beta` (momentum formulas, ids `B01` and up) or `Mine` (built by Joe on the page) |
| `one_stream` | true when it can be applied to any single stream: 53 Default and 11 Beta today |
| `preload` | `{stream: "TP", well: 3}`: what a Beta formula draws the moment it is opened, or null |
| `tip` | `{high, low, misleads, history}` in plain words, or null |
| `code_card` | `{sandbox, python, python_note, endpoint, sql, sql_params}`, or null. Text to read and copy. The server never runs the Python or SQL in it |
| `demo` | `{input: [120 numbers], output: [120 numbers or nulls], kind}` for the picture in the tooltip, or null |

Default and Beta use the same tooltip and the same dropdown, with a switch between the two. A Beta formula moves to Default only when Joe says so.

**3. `POST /formulas/{id}/apply`** `{stream: "TP", well: 3, params: {}}` returns the same body as `preview`, plus `code` (the editable code with the stream filled in) and `stream`. A formula that is not `one_stream` returns `ok: false` with a readable error. *Written and tested. It is in the starter code.*

**4. Joe's own formulas.** `POST /formulas` `{name, formula, unit, description, tip}` checks the formula through the calculation engine and saves it in the `Mine` pack with an id like `my-3`. It must use `X` for its stream. `PUT` and `DELETE /formulas/{id}` work on `Mine` only.

**5. `GET /stream?well=3&tags=TP,CP&speed=60`** is a live feed (`text/event-stream`) that replays the synthetic data at the given speed.

```
event: hello     data: {"start": 1780272000000, "step": 900000, "speed": 60}
id: 1780272900000
event: reading   data: {"time": 1780272900000, "values": {"TP": 203.0, "CP": null}}
event: quiet     data: {"time": 1780272900000}          (every 15 seconds with no reading)
```

Reconnecting with a `Last-Event-ID` header resumes after that reading. Browsers' built-in `EventSource` cannot send the sign-in header, so the page reads this with `fetch()`.

**6. `GET /health`** returns `{services: [{name, status, last_seen, lag_seconds, note}]}`. `status` is `ok`, `late`, `stopped` or `draft`. `draft` means the code exists but has never run against the real outside service.

**7. New function `signal_status(x, expected_down, brief="45m", frozen="3h", running=None)`** gives one of five words at every reading. `x` can be any stream. Give `running`, or a machine that is off and holding at zero reads as a frozen sensor:

| Word | When | What happens |
|---|---|---|
| `LIVE` | Readings arriving and changing | Everything runs |
| `BRIEF_GAP` | Missing for less than `brief` | Hold the last state, pause timers |
| `NO_SIGNAL` | Missing for longer than `brief` | Its own state. One alert per device, not one per tag |
| `EXPECTED_DOWN` | The `expected_down` condition is true. Only a planned stop counts. A trip does not | Close quietly, then warm up again on return |
| `FROZEN` | Number readings arriving, value unchanged for `frozen` while `running` is true | Distrust every result from this stream |

`EXPECTED_DOWN` wins over the others. `LIVE` is last.

**8. Test tags.** A device of type `TST`, number 90001, shown in every well's list under **Beta test bench**. Its tags are named `BT_…` and work everywhere a field tag works: `/series`, formulas, tables and the live feed. `GET /testbench` returns each tag's name, its shape in words, and the times its events start and end. These are public on purpose. They have nothing to do with `answer_key/`.

**9. Calculated streams.** A saved result that behaves like a measured stream.

| Call | Does |
|---|---|
| `GET /streams` | `{streams: [...]}`, built-in ones first (`DP`, `LOADSPAN`, `RATIO`, `QBASE`) |
| `POST /streams` `{name, source, params, title, description, well}` | Saves it and returns the entry (201). The first `output(...)` in `source` is the stream |
| `PUT /streams/{name}` | Same body, same name. Everything built on it follows |
| `DELETE /streams/{name}` | 409 with the users named when something depends on it |

`GET /workbench` lists them in `tags` with `type: "CALC"` and `group: "Calculated"`, plus `built_in`, `source`, `params`, `uses` (other calculated streams) and `inputs` (the measured streams underneath). Their names work in `/series`, `/apply`, `/calculations/preview` and every formula. **Finance:** send `market: "daily"` or `"hourly"` with the same body and the stream belongs to the Finance side (`side: "finance"`). It then appears in `GET /market` `tags` and works in `/market/series`, `/apply` and `/calculations/preview` with `market` set, on both bar sizes. Each side lists only its own. Names are shared, so one name cannot exist on both. Names are 2 to 40 letters, digits or underscores. Errors: 409 when the name is in use, 422 with the usual `{message, hint, line}` when the code does not run or uses its own result.

**10. Formulas on two streams.** When `choices` holds `X` and `Y` and `inputs` is empty, the formula needs a second stream. Set the lines that start `X =` and `Y =` in `code`, then call `/calculations/preview`. `/apply` stays for one stream. `partial`, `explained` and `leftover` also take a third stream as `given=`.

### If the other half is not there yet

The page must work against today's `main`. A missing field hides that one detail. A 404 falls back: apply a formula by replacing the `X = TP` line in its `code` and calling `preview`; live mode uses the existing replay.

## Additions and clarifications for the Beta branch

- A gap exactly at the brief limit is NO_SIGNAL. For the default, that is the third missing 15-minute slot. The timer gap policy defaults to pause. Select `gaps="restart"` for the older behavior.
- GET /sandbox/workbench includes 14 more tags. They share TST device 90001. Keep the bench group separate in the selector. Do not hard-code the number of rows.
- B18 remains unassigned for Joe. The multi-stream entries B28, B29 and B36 to B38 open in preview using the shipped code, alongside 32 single-stream Beta entries. A blank rank during warm-up is expected.
- GET /sandbox/stream keeps the original historical replay by default. With `mode=worker`, it reads live observations from the local worker. The hello event gives a base clock of 1,000 ms. A name absent from an event is not due at that instant. A key with explicit null was due and has no reading. The Last-Event-ID is an exclusive cursor. Without it, a new worker connection starts with the most recent ten seconds. The worker supplies the clock, so speed applies only to replay.
- Health reports the local Worker, API, SQLite and Replay. Redpanda and Redis remain drafts. The live store is distinct from the loaded history. Catalog queries and attention refer to history.
- GET /sandbox/queries wraps its list in queries. POST /sandbox/queries/{name} accepts named values directly or wrapped in params, and returns name, rows and count. GET /sandbox/attention returns assets and count.

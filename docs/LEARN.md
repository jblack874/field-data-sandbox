# Follow one tubing pressure reading

Choose **well 3**. Its rodlift controller is device **20003**. The equipment calls tubing pressure **F7**. The Workbench calls it **TP**. These names refer to the same instrument, in PSIG. The sandbox has two independent synthetic sources. Pick one clock before comparing numbers.

## A point on the historical chart

The following numbers were read from a clean seven-day sample, SQLite and the signed HTTP endpoint.

| Step | Where to look | What happened at 2026-12-01 00:00 UTC |
|---|---|---|
| Create | make_sample.py, device loop | The generator seeded this device with its number. The first row of 20003.csv has F7 = **191.897** and F8 = **88.072**. |
| Name | config/tags.json and calc/data.py, ALIASES | TP resolves to POC.F7. CP resolves to POC.F8. The pressure difference is **103.825 psi**. |
| Load | app.py, channel and db/load.py, load | The history loader copied the measurement into raw_reading. Query Q02 returned 191.897 at **1796083200000** ms. |
| Close | db/load.py, load and beta_results | Q03 for B04 returned 191.897 beside an empty result at **1796084100000** ms. The first bar closed 15 minutes after it started. The band needs more changes. Empty does not mean zero. |
| Request | calc/api.py, series inside make_router | GET /sandbox/series?well=3&tags=TP,CP&companyId=000 returned **191.897** in series.TP.values[0] after sign-in. This reader and the loader use the same source. It does not read the SQLite result back for plotting. |
| Draw | static/workbench.js, loadRaw and draw | The existing page stores the series in S.raw. Index zero belongs at start. Point i belongs at start + i × step, where step is 900000 ms. The matching SQL close is one step later. |

To put both pressures and a calculated line on the same time window, add TP and CP, then preview this in the editor.

```python
output("Tubing minus casing", TP - CP, unit="psi")
```

When either input is blank, leave the difference blank. Inspect the raw point, timestamp and unit before using a highlighted state.

## A point on the live clock

At the same chosen timestamp the independent five-second generator produced TP **186.78921** and CP **96.28435**, a difference of **90.50486 psi**. A logged run followed that pair through all three backend steps.

1. In live/generator.py, Generator.readings selected the due streams 20003.F7 and 20003.F8. The half-open interval was [1796083200000, 1796083201000).
2. In live/worker.py, Worker.tick called the worker's processing loop. In live/store.py, Store.append saved the values in readings. Reader.frames returned the same two numbers. The partial bar will remain open until the next quarter hour.
3. In live/web.py, worker_stream mapped the keys back to the requested names. The signed HTTP client received the following frame.

```json
{"time":1796083200000,"values":{"TP":186.78921,"CP":96.28435}}
```

The matching live page should plot those two values at the frame's time. The older page may only support historical charts. To inspect this feed independently use the worker example in API.md. A key absent from a frame is not due on that clock. A key sent with null was due and has no measurement.

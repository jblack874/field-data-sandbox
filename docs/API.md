# Beta API on the laptop

Start the local server, then open [the interactive documentation](http://127.0.0.1:8001/docs). Sign in with the demo account. Use **Authorize** to enter the token and supply company ID `000`. All paths below start with `/sandbox`. All times are UTC milliseconds. A missing reading stays `null`.

| Request | What you get |
|---|---|
| GET /functions | Function inputs, defaults and cautions |
| GET /workbench | Wells, field tags and the Beta test bench |
| GET /testbench | Public signal shapes and the start and end of each event |
| GET /series | Recorded values for the requested tags, one slot per 15 minutes |
| GET /formulas | Default, Beta and Mine, including pictures and copyable examples |
| POST /formulas | One checked expression saved in Mine. Use `X` as the stream |
| PUT /formulas/{id} | The updated Mine entry |
| DELETE /formulas/{id} | The deleted Mine ID |
| POST /formulas/{id}/apply | The editable formula and its results on one stream |
| POST /calculations/preview | Results of checked Workbench code |
| GET /queries | Catalog questions, named parameters, example values and SQL |
| POST /queries/{name} | Rows from one catalog question, with a five-second and 50,000-row limit |
| GET /attention | Live field signals at least as unusual as 1 in 500, with reasons |
| GET /health | Local checks, including any stopped service |
| GET /stream | A replay in server-sent events, with a reading ID for reconnecting |

## Run the examples together

The example saves, edits and removes just its own formula. It reads data from the current sample period. The code cards are for reading and copying. The server accepts only catalog names and named values on the query route.

```python
import requests

base = "http://127.0.0.1:8001"
session = requests.Session()
session.params = {"companyId": "000"}
login = session.post(base + "/zdapi/auth/login",
                     params={"username": "demo", "password": "demo"}, timeout=10)
login.raise_for_status()
session.headers["Authorization"] = "Bearer " + login.json()["token"]


def call(method, path, **options):
    reply = session.request(method, base + "/sandbox/" + path, timeout=20, **options)
    reply.raise_for_status()
    return reply.json()


print(call("GET", "functions")["functions"][0]["name"])
print(call("GET", "workbench")["wells"][0])
print(call("GET", "testbench")["tags"][0])
settings = {"well": 3, "tags": "TP,BT_HARD_DROP"}
data = call("GET", "series", params=settings)
print(data["series"]["TP"]["values"][:4])
print(len(call("GET", "formulas")["formulas"]))

mine = {"name": "My pressure", "formula": "abs(X - 200)", "unit": "psi",
        "description": "Distance from 200 psi", "tip": {"high": "Far from 200 psi"}}
key = call("POST", "formulas", json=mine)["id"]
try:
    print(call("PUT", "formulas/" + key, json=mine | {"formula": "abs(X - 180)"})["id"])
    applied = call("POST", "formulas/B04/apply",
                   json={"stream": "BT_HARD_DROP", "well": 3, "params": {}})
    if not applied["ok"]:
        raise ValueError(applied["errors"])
    print(applied["outputs"][0]["values"][-4:])
    preview = call("POST", "calculations/preview",
                   json={"source": applied["code"], "params": {}, "well": 3, "name": "Check"})
    print(preview["ok"])
finally:
    print(call("DELETE", "formulas/" + key))

print(call("GET", "health")["services"])
print(call("GET", "queries")["queries"][0]["question"])
start = data["start"]
end = start + data["count"] * data["step"]
values = {"well": 3, "tag": "TP", "start": start, "end": end, "formula": "B04"}
print(call("POST", "queries/Q03", json=values)["rows"][:2])
print(call("GET", "attention", params={"limit": 10})["assets"])

# Reconnect after the second-to-last slot. Only the last reading is due.
with session.get(base + "/sandbox/stream", params=settings | {"speed": 60},
                 headers={"Last-Event-ID": str(end - 2 * data["step"])},
                 stream=True, timeout=35) as feed:
    feed.raise_for_status()
    for line in feed.iter_lines(chunk_size=1, decode_unicode=True):
        if line:
            print(line)
```

For a complete replay, omit `Last-Event-ID`. A speed of 60 advances 15 minutes in 15 seconds. Save the ID on each `reading`. The `hello` and `quiet` messages leave that ID unchanged. A browser needs `fetch` so it can send the authorization header.

Query periods include the start and stop just before the end. A bar carries its **closing** timestamp, so the last bar closes at the end. Q10 and Q11 measure one-step moves and stop looking for a recovery at the first gap. Q17 checks the selected period against raw readings. Q18 reports the last load. An empty attention list is normal on a seven-day sample because Band Rarity needs 15 days of valid bands.

## Watching the worker

Omit mode for historical replay. Use the following after starting the local worker, with the signed client from the example. The live feed only includes keys sampled at a given instant. A missing key is different from a null reading. The worker sets the clock.

```python
import requests
with requests.Session() as client:
    base = "http://127.0.0.1:8001"
    client.params = {"companyId": "000"}
    sign_in = client.post(base+"/zdapi/auth/login", params={"username":"demo","password":"demo"},timeout=10)
    client.headers["Authorization"] = "Bearer "+sign_in.json()["token"]
    params = {"mode":"worker","well":3,"tags":"TP,CP,BT_STEADY"}
    with client.get(base+"/sandbox/stream",params=params,stream=True,timeout=25) as response:
        response.raise_for_status()
        for line in response.iter_lines(chunk_size=1):
            if line.startswith(b"data: ") and b'"values"' in line:
                print(line.decode())
                break
```

## Finance prices

`GET /sandbox/market?interval=hourly` lists the stocks and the real New York time of every saved bar. `interval` is `hourly` or `daily`. With nothing saved, `saved` is false and `commands` holds what to run.

`GET /sandbox/market/series?interval=daily&tags=NVDA,SPY` gives closes in consecutive slots, adjusted for splits and dividends. Slot `i` is `bars[i]` from the first call. The `start` and `step` only number the slots. They are not real times.

`POST /sandbox/calculations/preview`, `/states/explain`, `/calculations/compare` and `/formulas/{id}/apply` take `"market": "hourly"` or `"daily"` to run on prices instead of a well. Results in hours or seconds come back in bars.

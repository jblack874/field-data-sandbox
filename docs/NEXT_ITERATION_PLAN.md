# Next iteration implementation plan

**Draft 1, 2026-12-29.** Design and build plan for taking Field Data Sandbox from "runs on a laptop with fixed history" to "runs online, streams new data every 2 to 30 seconds, and texts you when an alarm holds."

**Jump to:** [Decisions](#1-decisions-to-make) · [Design](#3-design) · [Alarm logic](#4-alarm-logic) · [Texts](#5-texts) · [Libraries](#8-library-set) · [Build steps](#9-build-steps) · [ChatGPT handoff](#10-chatgpt-handoff)

**How to mark this up:** everything has a number. Write "D3: change to 14 days", "2.4: cut" or "L7: keep" and the plan can be updated from that.

---

## 1. Decisions to make

Each one has a default. Anything left blank goes with the default.

| # | Question | Default | Why it matters |
|---|---|---|---|
| D1 | How often does each stream update? | See [stream speeds](#32-stream-speeds) | Sets data volume and how tight alarm timing can be |
| D2 | What happens when a reading is missing? | Hold the last state, then send "signal lost" after 5 minutes | If missing means NORMAL, a dead sensor clears its own alarm |
| D3 | How long is full-speed data kept? | 7 days, then 1-minute summaries for 90 days | Full speed for 90 days would be about 17 GB |
| D4 | How do streams at different speeds combine? | Use each stream's latest value, up to 3 of its own intervals old | See [combining speeds](#33-combining-speeds) |
| D5 | When does a text go out? | When the state has held for its notify time, and again when it clears | One of the main causes of too many texts |
| D6 | What sends the text? | Twilio, with Pushover while Twilio approval is pending | See [texts](#5-texts) |
| D7 | Who can open the site? | Only people with a login | Changes sign-in, and who can trigger a text |
| D8 | Where does it run? | Render, 2 GB plan with a 10 GB disk | See [cost](#36-hosting-and-cost) |
| D9 | Does live data replace the 15-minute history? | No. Live is a separate page and separate storage | Keeps the Workbench, detector and scoring working as they are |

## 2. Goals and limits

**This iteration is finished when:**
1. All 508 streams receive new synthetic readings at 2 to 30 seconds, and keep going after a restart.
2. Calculated streams and alarm states update by themselves, with no page open.
3. A state that holds past its notify time sends one text, not zero and not several.
4. The chart moves as data arrives and shows the state behind it.
5. It runs on Render, and a bad release can be undone.

**Not in this iteration:** real field data, controlling equipment, several customers or companies, a phone app, machine learning.

**Rules that do not bend**
- Synthetic data only.
- This repository is public. Write the alarm logic fresh for this project; no employer code, data, tag names or limits.
- No passwords, phone numbers or keys in the repository.
- The screens are an original design, not a copy of another product.
- Alarms only inform. Nothing here controls equipment.

## 3. Design

### 3.1 How the parts fit

```mermaid
flowchart LR
  subgraph worker["Live worker, always running"]
    G["Generator"] --> C["Calculated streams"]
    C --> R["State rules"]
    S["Text sender"]
  end
  DB[("SQLite on the Render disk")]
  subgraph web["Web server, today's app.py"]
    P["Live push"]
    A["API, Trends, Workbench"]
  end
  G --> DB
  C --> DB
  R -->|"states and waiting texts"| DB
  DB --> S
  S --> T["Twilio or Pushover"] --> Phone["Your phone"]
  DB --> P --> B["Live page"]
  DB --> A
```

Two programs run side by side on one server and share one database file. If the web page is slow or restarts, alarms keep running. If either program stops, both restart together.

**One pass of the worker, about once a second**
1. Work out which streams are due and get their readings.
2. Update the calculated streams.
3. Run each rule and move its state.
4. Save readings, states and any waiting text together, so a crash never leaves a state change without its text.
5. The text sender picks up waiting texts on its own, so a slow text service never delays data.

**Why not reuse the Workbench engine as it is?** It recalculates the whole history on a 15-minute grid each time, which suits analysis. At 2 seconds, 90 days is 3.9 million steps for every stream. The live worker keeps a small running window per rule and only handles new readings. The Workbench stays the place to design a formula. A test checks that both give the same answer on the same data.

### 3.2 Stream speeds

A starting split of today's 508 streams. Edit freely.

| Every | Streams | Count |
|---|---|---:|
| 2 s | Rod loads, motor current, compressor suction, discharge, engine speed, vibration | 87 |
| 5 s | Tubing and casing pressure, pump speed and fillage, meter pressures and flow, compressor oil pressure | 178 |
| 30 s | Temperatures, battery, runtime, yesterday's volume, all status text and alarm flags | 243 |

That is about 87 readings a second, or 7.5 million a day. A test on 2026-12-29 wrote one full day at this rate to SQLite: 190 MB, slowest save 43 ms, and reading back an hour of a 2-second stream took 2 ms. That was a Linux test machine, not Render.

### 3.3 Combining speeds

Synthetic data puts every stream on the same clock, so there are no clock offsets to fix. One question remains: a 2-second stream minus a 30-second stream needs a rule for the seconds in between.

**Default:** use the latest value of each input, as long as it is no older than 3 of its own intervals. Older than that counts as missing. A calculated stream updates whenever its fastest input does.

Averages cover a length of time, not a count of readings, so changing a stream's speed does not change what "5-minute average" means.

### 3.4 Storage

| Table | Holds | Kept |
|---|---|---|
| `streams` | Name, device, unit, interval, whether calculated | Always |
| `readings` | Stream, time, value | 7 days |
| `minutes` | Minimum, maximum, average and count per minute | 90 days |
| `states` | Current state and running timers for each rule and device | Latest |
| `events` | Every enter, exit, notify and signal lost, with the reason | Always |
| `texts` | Every message: waiting, sent, delivered or failed | Always |

SQLite is enough while one server does the writing. Moving to PostgreSQL makes sense when a second server or heavy outside use appears, and only `live/store.py` should need to change.

### 3.5 Live chart

The server pushes new readings to the page about once a second, over a one-way connection built into FastAPI (Server-Sent Events).

- **Reconnects by itself.** The page says what it last received and gets what it missed. Render ends any connection at 100 minutes, so this will happen daily.
- **Sign-in needs a small change.** The browser's streaming connection cannot send today's token header, so the live page uses a secure sign-in cookie. The zdSCADA-style API keeps its token.
- **Long ranges use the 1-minute summaries,** drawn as a minimum-to-maximum band so spikes stay visible.
- **Late data is obvious.** The page shows the age of the newest reading, and says so when the feed stops.

**Live page layout, first sketch**

```
┌───────────────────────────────────────────────────────────────┐
│ Field Data Sandbox   Trends  Workbench  Live    ● live, 1 s ago │
├──────────────┬────────────────────────────────────────────────┤
│ Wells        │  Well 07 · CRITICAL for 4 min                  │
│ 01  NORMAL   │  ┌──────────────────────────────────────────┐  │
│ 02  NORMAL   │  │ tubing, casing, differential, average    │  │
│ 07  CRITICAL │  │ state shaded behind, limits as lines     │  │
│ 12  WATCH    │  └──────────────────────────────────────────┘  │
│ 19  NO SIGNAL│  15 min   1 h   6 h   24 h        Pause        │
│              ├────────────────────────────────────────────────┤
│ worst first  │  Events: time, change, reason, text status     │
└──────────────┴────────────────────────────────────────────────┘
```

### 3.6 Hosting and cost

| Item | Cost |
|---|---|
| Render web service, 2 GB and 1 CPU | $25 a month |
| Render disk, 10 GB at $0.25 per GB | $2.50 a month |
| Twilio registration for an individual | About $20 once, then $2 a month, plus the phone number and each message |
| Pushover, if used | $4.99 once per platform |

Prices checked 2026-12-29. Confirm before paying.

- **A disk means a short gap on every release,** because Render stops the old copy before starting the new one. The generator fills the gap when it starts again, and no text goes out for anything that happened more than 5 minutes ago.
- **Only the disk survives a release.** Live data, saved calculations and synthetic history all move under one `STORAGE_DIR` folder.
- Later: a second copy for testing, at the same cost again.

## 4. Alarm logic

This is the calculated-stream and rule design as described by Joe, with a deadband added so a value sitting on the limit cannot send a stream of texts.

```mermaid
flowchart LR
  N(["NORMAL"]) -->|"past the enter limit for the enter time"| H(["HIGH"])
  H -->|"back past the clear limit for the clear time"| N
  H -.->|"still HIGH after the notify time"| X["One text"]
  N & H -->|"no readings for the signal time"| S(["NO SIGNAL"])
  S -->|"readings return, timers start over"| N
```

**A rule is settings, not code**

```json
{
  "name": "tubing_casing_dp",
  "applies_to": "POC",
  "input": "rolling_avg(TP - CP, '5m')",
  "state": "HIGH",
  "enter": 100, "enter_for": "30s",
  "clear": 85,  "clear_for": "20s",
  "notify_after": "60s",
  "on_missing": "hold", "signal_lost_after": "5m",
  "text": "{well}: differential {value} psi, HIGH for {duration}"
}
```

These numbers are demonstration values, not operating limits.

**Details that decide whether it behaves**

| Case | Rule |
|---|---|
| Reading between the two limits | Keep the state. Both timers start over |
| One missing reading | Keep the state. Both timers start over |
| Several levels, such as WATCH and CRITICAL | Each has its own timers. The most serious active one is shown |
| Restart while a timer is running | Timers are saved with the data, so they carry on |
| Exit on missing data | Available with `"on_missing": "exit"`, but not the default |
| Clearing before the notify time | Recorded as an event, no text |

**Test case every version must pass.** Input arrives every 10 seconds, using the rule above.

| Time | Average | State | Event |
|---|---:|---|---|
| 0:00 | 80 | NORMAL | |
| 0:10 | 105 | NORMAL | |
| 0:20 | 110 | NORMAL | |
| 0:30 | 120 | NORMAL | |
| 0:40 | 130 | HIGH | enter |
| 0:50 | 90 | HIGH | |
| 1:00 | missing | HIGH | |
| 1:10 | 95 | HIGH | |
| 1:20 | 120 | HIGH | |
| 1:30 | 125 | HIGH | |
| 1:40 | 84 | HIGH | notify |
| 1:50 | 80 | HIGH | |
| 2:00 | 90 | HIGH | |
| 2:10 | 84 | HIGH | |
| 2:20 | 82 | HIGH | |
| 2:30 | 80 | NORMAL | exit |

At 1:40 the text still goes out although the value has just dropped, because the state has not cleared yet.

## 5. Texts

### 5.1 Which service

| Option | Reaches | Setup | Fit |
|---|---|---|---|
| **Twilio** | Any phone, as a real text | Register, then up to 5 business days for review | Main choice |
| **Pushover** | A phone with its app | Same day | Good while waiting, and repeats until acknowledged |
| Email-to-text addresses (`@txt.att.net` and similar) | | | **Avoid.** AT&T closed its address in June 2025, T-Mobile stopped delivering in late 2024, and Verizon closes by March 31, 2027 |
| Twilio toll-free number | Any phone | Separate verification | Twilio says these are not meant for hobby projects |

**Start Twilio registration early.** It is the only step here with an outside wait, and it asks for:
- [ ] A US address and mobile number, and no business tax ID. With a tax ID it is a different registration path
- [ ] A description of the messages and two samples
- [ ] How people agree to receive them
- [ ] Web addresses for a privacy policy and terms, so two short pages have to exist first (step 0.4)

### 5.2 How a text gets sent

```mermaid
sequenceDiagram
  participant R as State rules
  participant D as Database
  participant S as Text sender
  participant T as Twilio
  R->>D: Save the state change and one waiting text together
  S->>D: Pick up waiting texts
  S->>S: Check limits and the off switch
  S->>T: Send
  T-->>S: Accepted, with a message ID
  S->>D: Mark as sent
  T-->>D: Delivered or failed, through a signed callback
```

### 5.3 Protection against too many texts
- **One text per alarm per step.** The database refuses a second copy of the same event.
- **Off switch.** `TEXT_MODE` is `off`, `log` (write it down, send nothing) or `live`. It starts as `log` everywhere.
- **Limits.** At most 10 texts an hour. Past that, one summary text.
- **Grouping.** Several alarms within 30 seconds become one text.
- **Known recipients only.** Numbers come from settings on the server, never from the page.
- **Failures.** Try again after 10 s, 60 s and 5 min, then mark as failed and show it on the page.

If the server dies in the moment between Twilio accepting a text and the database recording it, that text can be sent twice. The design prefers a rare duplicate to a missed alarm.

**Sample:** `SANDBOX Well 07: differential 131 psi, HIGH for 1 min. Synthetic data.`

## 6. Files

New files only. Everything else stays where it is.

```
field-data-sandbox/
  live/
    contract.py          shared data shapes, agreed first and then frozen
    streams.json         every stream, its interval and unit
    rules.json           alarm rules
    generator.py         synthetic readings
    calculated.py        rolling averages, differences and other calculated streams
    rules.py             states, timers and events
    store.py             the only file that touches the live database
    worker.py            the once-a-second loop
    texts/
      sender.py          waiting texts, retries, limits, off switch
      twilio.py          Twilio
      pushover.py        Pushover
      fake.py            used by tests and by "log" mode
    web.py               live push, sign-in cookie, event list, Twilio callback
    tests/
  static/
    live.html, live.js, live.css
    privacy.html, terms.html
  start.py               starts the web server and the worker together
  render.yaml            Render settings
  requirements.txt       exact versions
  requirements-dev.txt   testing and scanning tools
  .github/workflows/
    tests.yml            tests on every change
    security.yml         weekly and on every change
  docs/
    NEXT_ITERATION_PLAN.md
    RUNBOOK.md           release, undo, restore, when texts stop
```

**Who may use what.** An arrow means "uses".

```mermaid
flowchart TD
  worker --> generator & calculated & rules & store & sender["texts/sender"]
  web --> store
  sender --> store
  sender --> services["twilio, pushover or fake"]
  generator --> contract
  calculated --> contract
  rules --> contract
  store --> contract
```

`generator`, `calculated` and `rules` never touch the database, the clock or the network. They take readings in and hand results back, so they can be tested without a server and swapped without breaking anything else.

## 7. Who builds what

| Part | Lead | Reviewer |
|---|---|---|
| `generator.py`, `calculated.py`, `rules.py`, their JSON files and tests | Joe with ChatGPT | Claude checks against the contract and test case |
| `contract.py` | Agreed by both before other work | Joe approves |
| `store.py`, `worker.py`, `texts/` | Claude | Joe |
| `web.py`, live page | Claude | Joe |
| Hosting, automatic tests, monitoring | Claude | Joe |
| Accounts, keys, phone numbers, payments | Joe only | |

**Workflow**

```mermaid
flowchart LR
  I["Pick a step number"] --> B["Branch: live/2.3-rules"]
  B --> W["Build with ChatGPT or Claude"]
  W --> PR["Pull request"]
  PR --> T{"Tests and scans pass?"}
  T -->|no| W
  T -->|yes| J["Joe reviews and merges"]
  J --> D["Joe presses Deploy on Render"]
  D --> K{"Checks pass?"}
  K -->|no| U["Undo to the last release"]
```

One step per pull request. Two assistants never edit the same file at the same time.

**The contract, draft**

```python
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class Reading:
    stream: str                 # "20001.F7", or "20001.DP_AVG" for a calculated stream
    ts: int                     # milliseconds, UTC
    value: float | str | bool | None


@dataclass(frozen=True)
class StateEvent:
    rule: str                   # "tubing_casing_dp"
    device: str                 # "20001"
    ts: int                     # the reading that confirmed the change
    kind: Literal["enter", "exit", "notify", "signal_lost"]
    state: str                  # "HIGH"
    previous: str               # "NORMAL"
    value: float | None
    why: str                    # "average 131 psi, at or above 100 for 30 s"


class Generator(Protocol):
    def readings(self, start: int, end: int) -> list[Reading]: ...   # same times in, same readings out


class Rules(Protocol):
    def step(self, now: int, new: list[Reading]) -> tuple[list[Reading], list[StateEvent]]: ...
    def save(self) -> dict: ...                                      # timers and windows, as plain JSON
    def load(self, saved: dict) -> None: ...
```

## 8. Library set

Versions checked on PyPI on 2026-12-29. Pin exact versions in step 0.2.

| # | Need | Library | Version | License | When |
|---|---|---|---|---|---|
| L1 | Web server and live push | [FastAPI](https://fastapi.tiangolo.com/), [Uvicorn](https://www.uvicorn.org/) | 0.170.4, 0.58.0 | MIT, BSD | Already used |
| L2 | Live database | [SQLite](https://www.sqlite.org/), included with Python | | Public domain | Phase 1 |
| L3 | Charts | [Apache ECharts](https://echarts.apache.org/) | 5.6.0 | Apache 2.0 | Already used |
| L4 | Texts | [twilio](https://www.twilio.com/docs/libraries/python) | 9.14.1 | MIT | Phase 3 |
| L5 | Text backup | [Pushover API](https://pushover.net/api), called with httpx | | Paid service | Phase 3 |
| L6 | Tests | [pytest](https://docs.pytest.org/), [Hypothesis](https://hypothesis.readthedocs.io/) | 9.2.0, 6.179.0 | MIT, MPL 2.0 | Phase 0 |
| L7 | Browser tests | [Playwright](https://playwright.dev/python/) | 1.66.1 | Apache 2.0 | Phase 4 |
| L8 | Known holes in libraries | [pip-audit](https://github.com/pypa/pip-audit) | 2.10.1 | Apache 2.0 | Phase 0 |
| L9 | Unsafe code patterns | [Bandit](https://bandit.readthedocs.io/) | 1.9.4 | Apache 2.0 | Phase 0 |
| L10 | Leaked keys | [Gitleaks](https://github.com/gitleaks/gitleaks) | Pin at setup | MIT | Phase 0 |
| L11 | Searchable logs | [structlog](https://www.structlog.org/) | 26.1.0 | MIT or Apache 2.0 | Phase 5 |
| L12 | Error reports | [GlitchTip](https://glitchtip.com/), through [sentry-sdk](https://docs.sentry.io/platforms/python/) | 3.1.0 | MIT | Phase 5 |
| L13 | Database backup | [Litestream](https://litestream.io/) | Pin at setup | Apache 2.0 | Phase 5 |
| L14 | Odd API input | [Schemathesis](https://schemathesis.readthedocs.io/) | 4.36.5 | MIT | Phase 5 |
| L15 | Load | [Locust](https://locust.io/) | 2.49.0 | MIT | Phase 5 |
| L16 | Metrics | [prometheus-client](https://prometheus.github.io/client_python/) | 0.27.0 | Apache 2.0 and BSD | Later |
| L17 | Request tracing | [OpenTelemetry](https://opentelemetry.io/docs/languages/python/) | 0.67b2 | Apache 2.0 | Later |

L16 and L17 wait because one server with one user gets little from them. Adding them later does not change the design.

## 9. Build steps

Each phase works on its own and can be stopped after.

### Phase 0: Set the ground
- [ ] **0.1** Answer the decisions in section 1.
- [ ] **0.2** Pin exact library versions. Split testing tools into their own file.
- [ ] **0.3** Run tests and scans automatically on every pull request.
- [ ] **0.4** Write short privacy and terms pages. Start Twilio registration once they are online.
- [ ] **0.5** Agree on `contract.py` and freeze it.

**Done when:** a pull request with a deliberately broken test is blocked.

### Phase 1: Live data
- [ ] **1.1** List all 508 streams with intervals in `streams.json`.
- [ ] **1.2** Generator: the same time always gives the same reading, so gaps can be refilled exactly.
- [ ] **1.3** On-demand events, such as "push well 07 to HIGH for 3 minutes", so alarms can be tested when you want.
- [ ] **1.4** Live database, 1-minute summaries and clean-up of old readings.
- [ ] **1.5** Worker loop that catches up after a pause.

**Done when:** it runs for 24 hours, is stopped and started twice, and no stream has a missing or repeated reading.

### Phase 2: Calculated streams and states
- [ ] **2.1** Calculated streams: difference, change over time, rolling average.
- [ ] **2.2** Combining streams of different speeds, per D4.
- [ ] **2.3** Rules with enter, clear, notify and missing-data handling.
- [ ] **2.4** Save timers and pick them up after a restart.
- [ ] **2.5** Check the live results against the Workbench on the same data.

**Done when:** the section 4 table matches exactly, including with a restart after every single row.

### Phase 3: Texts
- [ ] **3.1** Waiting texts, limits, grouping and the off switch, with the fake service.
- [ ] **3.2** Pushover, for a real alert on your phone the same day.
- [ ] **3.3** Twilio, with delivery results coming back.
- [ ] **3.4** Failure tests: service down, slow, or refusing, and a restart halfway through.

**Done when:** a triggered event sends one text and a clear, a value bouncing on the limit for an hour sends no more than the rule allows, and nothing is sent in `log` mode.

### Phase 4: Live page
- [ ] **4.1** Sign-in cookie and live push.
- [ ] **4.2** Chart that moves, with state shading and limit lines.
- [ ] **4.3** Well list, worst first, and an event list with text status.
- [ ] **4.4** Reconnect, pause and "no new data" handling.

**Done when:** a page left open for 8 hours is still correct, and one that lost its connection for 5 minutes has no gap.

### Phase 5: Ready to go online
- [ ] **5.1** Move everything saved under one `STORAGE_DIR`.
- [ ] **5.2** Refuse to start online with the default password. Slow down repeated failed sign-ins.
- [ ] **5.3** Web pages sign in without putting the password in the address. The zdSCADA-style API call keeps its shape.
- [ ] **5.4** Health check that fails when no reading has arrived for 60 seconds.
- [ ] **5.5** Logs, error reports, and nightly backup outside Render. Practice one restore.
- [ ] **5.6** Load test: 10 pages open for an hour.

**Done when:** the backup has been restored into an empty folder and opened.

### Phase 6: Put it on Render
- [ ] **6.1** `render.yaml`, `start.py` and settings. Releases happen only when you press Deploy.
- [ ] **6.2** First release with texts in `log` mode. Leave it for 24 hours.
- [ ] **6.3** Turn on texts for one rule on one well, then the rest.
- [ ] **6.4** Write `RUNBOOK.md` by doing each task once: release, undo, restore, texts stopped.

**Done when:** you have undone a release yourself using only the runbook.

**Order.** Phase 0 comes first. After the contract is frozen, phases 1 and 2 (ChatGPT) and the fake-service part of phase 3 (Claude) can run at the same time. Phase 4 needs phase 1. Phase 6 needs everything.

### What could go wrong

| # | Risk | Plan |
|---|---|---|
| R1 | Twilio approval is slow or refused | Pushover works without it |
| R2 | A bad rule sends too many texts | Hourly limit, `log` mode first, off switch |
| R3 | The worker stops and nobody notices | Health check restarts it. The page shows the data's age |
| R4 | The disk fills | Clean-up by age, and a warning at 80% |
| R5 | Two assistants build pieces that do not fit | Frozen contract, shared test case, one step per pull request |
| R6 | Render is slower than the test machine | Measure in 6.2 before turning texts on |

## 10. ChatGPT handoff

Paste this to start phases 1 and 2.

```text
You are building three Python files for my public repo jblack874/field-data-sandbox:
live/generator.py, live/calculated.py and live/rules.py, plus live/streams.json, live/rules.json and tests.

Read docs/NEXT_ITERATION_PLAN.md first. Sections 3.2, 3.3, 4, 6 and 7 are the spec. Device and tag names come
from config/devices.json and config/tags.json. Do not rename them.

Rules:
- Follow the contract in section 7 exactly. If it needs to change, stop and tell me why.
- No database, network, files, sleeping or reading the clock in these three files. Time is passed in.
- The same start and end times must always give the same readings.
- Keep a running window per rule and device. Never recalculate the whole history.
- save() and load() must continue a running timer exactly.
- Standard library and numpy only.
- Do not edit any other file.
- Synthetic data only, and no code or values from any employer.

Tests must include the table in section 4, that table again with save() and load() after every row, a missing-data
case, and a value bouncing on the limit.

Do one step at a time, starting with 1.1. Return complete files, each in its own code block with its path on the
first line. Say what you did not test.
```

## Sources
Checked 2026-12-29.
- Render: [pricing](https://render.com/pricing), [disks](https://render.com/docs/disks), [100-minute limit](https://render.com/articles/why-does-my-render-app-time-out-after-30-seconds)
- FastAPI: [Server-Sent Events](https://fastapi.tiangolo.com/tutorial/server-sent-events/)
- Twilio: [registering as an individual](https://www.twilio.com/docs/messaging/compliance/a2p-10dlc/direct-sole-proprietor-registration-overview), [fees](https://help.twilio.com/articles/1260803965530-What-pricing-and-fees-are-associated-with-the-A2P-10DLC-service-), [toll-free limits](https://help.twilio.com/articles/20212966914075-Toll-Free-Verification-and-Developers-Navigating-the-New-Restrictions)
- Pushover: [pricing](https://pushover.net/pricing), [repeating until acknowledged](https://support.pushover.net/s1-pushover/knowledgebase/c3-common-problems)
- Email-to-text closures: [carrier status](https://sigspan.com/carrier-gateway-shutdown)

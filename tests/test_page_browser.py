"""Drives the Workbench page in a real browser.

Needs `pip install playwright` and `playwright install chromium`. Without them these tests are skipped.
Two servers are used: the app as it is, and the same app with a stand-in for the routes in the shared contract that the
backend has not added yet. The stand-in only proves that the page reads the agreed shapes. It says nothing about the real backend.
"""
import json
import os
import re
import socket
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from playwright.sync_api import Error, sync_playwright

import app as server
from calc.data import WellData

START, STEP, DAYS = pd.Timestamp("2026-06-01"), 900, 20
N = DAYS * 96


def write_data(folder):
    """20 days for wells 1 and 3. Tubing pressure on well 3 has one of everything that can go wrong with a signal."""
    rng = np.random.default_rng(7)
    times = START + pd.to_timedelta(np.arange(N) * STEP, unit="s")
    for device in (10001, 10003, 20001, 20003, 30001):
        fields = server.TAGS[{1: "MTR", 2: "POC", 3: "CMP"}[device // 10000]]["fields"]
        frame = pd.DataFrame({"dateTime": times.strftime(server.FMT)})
        for f in fields:
            wave = 1 + 0.02 * np.sin(np.arange(N) / 15) + rng.normal(0, 0.004, N)
            frame[f["id"]] = np.round(f["sample"] * wave, 3) if f["dataType"] == "NUMBER" else f["sample"]
        if device == 20003:
            last = N - 5 * 96
            frame.loc[last:last + 1, "F7"] = np.nan  # brief gap: 30 minutes
            frame.loc[last + 96:last + 120, "F7"] = np.nan  # no signal: 6 hours
            frame.loc[last + 200:last + 240, "F7"] = 185.0  # frozen: 10 hours
            frame.loc[last + 300:last + 330, "S1"] = "IDLE"
            frame.loc[last + 400, "F7"] = np.nan
            frame.loc[last + 402, "F7"] = np.nan  # one reading alone between two gaps
        if device == 30001:
            frame.loc[N - 200:N - 120, "F4"] = 0.0  # a trip: the speed sits at zero for 20 hours
            frame.loc[N - 200:N - 120, "S1"] = "DOWN"
        frame.to_csv(folder / f"{device}.csv", index=False)


# ---------------------------------------------------------------- a stand-in for the agreed backend

BETA = [("B03", "Rolling Delta RSI", "rolling_zscore(X, \"6h\")"), ("B05", "Kalman Speed", "rolling_zscore(delta(X, \"2h\"), \"6h\")"), ("B08", "Band Rarity", "rolling_zscore(X, \"30d\")")]


def agreed_backend(inner):
    """The app plus contract items 1 to 6, written from the contract text. Beta formulas here are placeholders with the real ids."""
    outer, mine, drops = FastAPI(), {}, {"left": 1}

    def beta(fid, name, formula):
        code = f'# {fid} {name}\nX = TP\nRESULT = {formula}\noutput("{name}", RESULT)\n'
        return {"id": fid, "name": name, "category": "Momentum", "formula": formula, "unit": None, "description": f"Stand-in for {name}.", "code": code, "functions": ["rolling_zscore"],
                "inputs": [], "choices": ["X"], "equipment": ["Any"], "windows": ["6h"], "limitations": [], "version": 1, "library": "Beta", "one_stream": True, "preload": {"stream": "TP", "well": 3},
                "tip": {"high": "Moving up hard.", "low": "Moving down hard.", "misleads": "Right after a gap.", "history": "Needs 6 hours."},
                "code_card": {"sandbox": code, "python": "print('copy me')", "python_note": "Needs numpy.", "endpoint": "POST /sandbox/formulas/" + fid + "/apply", "sql": "select 1", "sql_params": {"well": 3}},
                "demo": {"input": [float(i % 20) for i in range(120)], "output": [None] * 10 + [float(i % 7) for i in range(110)], "kind": "num"}}

    def all_formulas():
        from calc.templates import catalog
        default = [f | {"library": "Default", "one_stream": "X" in f["choices"] and not {"Y", "B", "G"} & set(f["choices"]) and not f["inputs"], "preload": None, "tip": None, "code_card": None, "demo": None} for f in catalog() if f.get("library", "Default") == "Default"]
        return default + [beta(*b) for b in BETA] + list(mine.values())

    @outer.get("/sandbox/formulas")
    def formulas():
        return {"formulas": all_formulas()}

    @outer.post("/sandbox/formulas", status_code=201)
    async def add(request: Request):
        body = await request.json()
        fid = f"my-{len(mine) + 1}"
        mine[fid] = beta(fid, body["name"], body["formula"]) | {"library": "Mine", "category": "Mine", "preload": None, "description": body["description"], "tip": body["tip"], "demo": None, "code_card": None}
        return mine[fid]

    @outer.post("/sandbox/formulas/{fid}/apply")
    async def apply(fid: str, request: Request):
        from fastapi.testclient import TestClient
        body, f = await request.json(), next((x for x in all_formulas() if x["id"] == fid), None)
        if f is None:
            return JSONResponse({"detail": "No such formula"}, 404)
        code = f["code"].replace("X = TP", f"X = {body['stream']}", 1)
        reply = TestClient(inner).post("/sandbox/calculations/preview", params={"companyId": "000"}, headers={"Authorization": request.headers["authorization"]},
                                       json={"source": code, "params": body["params"], "name": "apply", "well": body["well"]}).json()
        return reply | {"code": code, "stream": body["stream"]}

    @outer.get("/sandbox/health")
    def health():
        return {"services": [{"name": "API", "status": "ok", "last_seen": None, "lag_seconds": 0, "note": ""}, {"name": "Text alerts", "status": "draft", "last_seen": None, "lag_seconds": None, "note": "Never sent a real text"}]}

    @outer.get("/sandbox/stream")
    def stream(request: Request, well: int, tags: str, speed: float):
        first = int(START.timestamp()) * 1000
        last = int(request.headers.get("last-event-id") or first - STEP * 1000)
        outer.state.asked.append(last)

        def send():
            yield "event: hello\ndata: " + json.dumps({"start": first, "step": STEP * 1000, "speed": speed}) + "\n\n"
            at, sent = last, 0
            while at < first + (N - 1) * STEP * 1000:
                at += STEP * 1000
                yield f"id: {at}\nevent: reading\ndata: " + json.dumps({"time": at, "values": {}}) + "\n\n"
                sent += 1
                if drops["left"] and sent == 8:
                    drops["left"] -= 1
                    return  # the line drops once, so the page must come back by itself
                time.sleep(0.05)
        return StreamingResponse(send(), media_type="text/event-stream")

    outer.state.asked = []
    outer.mount("/", inner)
    return outer


def start(application):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    runner = uvicorn.Server(uvicorn.Config(application, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=runner.run, daemon=True).start()
    while not runner.started:
        time.sleep(0.05)
    return f"http://127.0.0.1:{port}"


@pytest.fixture(scope="module")
def sites(tmp_path_factory):
    folder = tmp_path_factory.mktemp("page")
    write_data(folder)
    kept = server.DATA, server.USERDATA
    server.DATA, server.USERDATA = folder, tmp_path_factory.mktemp("user")
    server.load.cache_clear()
    agreed = agreed_backend(server.app)
    yield {"today": start(server.app), "agreed": start(agreed), "stand_in": agreed}
    server.DATA, server.USERDATA = kept
    server.load.cache_clear()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=os.environ.get("PAGE_TEST_BROWSER"))
        except Error as error:
            pytest.skip(f"no browser: {error}")
        yield b
        b.close()


@pytest.fixture
def visit(browser):
    opened = []

    def go(base, **options):
        context = browser.new_context(viewport=options.pop("viewport", {"width": 1440, "height": 900}), **options)
        if os.environ.get("ECHARTS_FILE"):  # for a machine that cannot reach the chart library's site
            context.route("https://cdn.jsdelivr.net/**", lambda r: r.fulfill(path=os.environ["ECHARTS_FILE"], content_type="application/javascript"))
        page = context.new_page()
        page.problems = []
        page.on("pageerror", lambda e: page.problems.append(str(e)))
        page.goto(f"{base}/workbench")
        page.fill("#auth-user", "demo")
        page.fill("#auth-pass", "demo")
        page.click("#auth-form button")
        page.wait_for_selector(".stream .spark path")
        opened.append((context, page))
        return page
    yield go
    for context, page in opened:
        problems = page.problems
        context.close()
        assert not problems


# ---------------------------------------------------------------- helpers

CHART = "echarts.getInstanceByDom(document.querySelector('#chart')).getOption()"


def switch(page, title):
    page.click(f'button[aria-label="Draw {title}"]')


def calc_off(page):
    page.click('button[aria-label="Show the calculation from the code panel"]')


def put(page, stream, fid, library="Default"):
    page.click(f'button[aria-label="Put a formula on {stream}"]')
    page.click(f'.fx-menu .seg button:has-text("{library}")')
    had = page.locator(".applied").count()
    page.click(f'[data-fx="{fid}"]')
    page.wait_for_function(f"document.querySelectorAll('.applied').length === {had + 1}")
    page.wait_for_function("![...document.querySelectorAll('.applied .value')].some((x) => x.textContent === '…')")


def series(page):
    return page.evaluate(f"{CHART}.series.map((s) => s.id)")


def add_step(page, chain, name):
    page.click(f'[data-focus="add:{chain}"]')
    page.fill(".fx-menu input[type=search]", name)
    page.click(f'[data-fn="{name}"]')


def builder_code(page):
    return page.evaluate("document.querySelector('#fb-code .CodeMirror').CodeMirror.getValue()")


# ---------------------------------------------------------------- today's server

def test_eight_streams_and_three_formulas_come_back_after_a_reload(sites, visit):
    page = visit(sites["today"])
    calc_off(page)
    streams = ["Tubing Pressure", "Casing Pressure", "Flow Rate", "Flow Temp", "Pump Speed", "Pump Fillage", "Motor Current", "Well State"]
    for title in streams:
        switch(page, title)
    for fid in ("121", "134", "165"):
        put(page, "Tubing Pressure", fid)
    assert page.locator(".stream.on").count() == 8 and page.locator(".applied.on").count() == 3
    drawn = series(page)
    assert {"tag:TP", "tag:CP", "tag:Q", "strip-tag:WELL"} <= set(drawn) and sum(x.startswith("row-a") for x in drawn) == 2
    for name in ("Rolling Arithmetic Mean", "Rolling Z-Score", "Persistent High Condition"):
        box = page.locator(f'button[aria-label="Draw {name} on Tubing Pressure"]')
        box.click()
        assert box.get_attribute("aria-checked") == "false"
        box.click()
        assert box.get_attribute("aria-checked") == "true"
    for title in streams:
        switch(page, title)
    assert page.locator(".stream.on").count() == 0
    for title in streams:
        switch(page, title)
    page.wait_for_timeout(500)
    before = sorted(series(page))
    page.reload()
    page.wait_for_selector(".stream .spark path")
    page.wait_for_function("document.querySelectorAll('.applied .value').length === 3 && ![...document.querySelectorAll('.applied .value')].some((x) => x.textContent === '…')")
    page.wait_for_timeout(300)
    assert sorted(series(page)) == before


def test_a_third_unit_opens_a_second_lane(sites, visit):
    page = visit(sites["today"])
    calc_off(page)
    for title in ("Tubing Pressure", "Casing Pressure", "Flow Rate"):
        switch(page, title)
    assert page.evaluate(f"{CHART}.grid.length") == 1 and page.evaluate(f"{CHART}.yAxis.length") == 2
    switch(page, "Flow Temp")
    assert page.evaluate(f"{CHART}.grid.length") == 2
    lefts = page.evaluate(f"{CHART}.grid.map((g) => [g.left, g.right])")
    assert lefts[0] == lefts[1]  # both lanes line up in time


def test_every_reading_in_view_is_drawn(sites, visit):
    page = visit(sites["today"])
    calc_off(page)
    switch(page, "Flow Rate")
    for name, count in (("24h", 96), ("7d", 672), ("All", N)):
        page.click(f'#ranges button:text-is("{name}")')
        assert page.evaluate(f"{CHART}.series.find((s) => s.id === 'tag:Q').data.length") == count
        assert page.evaluate(f"{CHART}.series.find((s) => s.id === 'tag:Q').sampling") == "none"


def test_gaps_frozen_and_expected_down_are_told_apart(sites, visit):
    page = visit(sites["today"])
    page.select_option("#sel-well", "3")
    page.wait_for_timeout(600)
    calc_off(page)
    switch(page, "Tubing Pressure")
    page.wait_for_timeout(300)
    words = page.locator(".key-item").all_inner_texts()
    assert {"Brief gap", "No signal", "Frozen", "Expected down"} <= set(words)
    line = page.evaluate(f"(({{ series }}) => series.find((s) => s.id === 'tag:TP'))({CHART})")
    assert line["connectNulls"] is False and sum(p[1] is None for p in line["data"]) == 2 + 25 + 2
    assert page.evaluate(f"{CHART}.series.find((s) => s.id === 'tag:TP-lone').data.length") == 1  # the reading alone between two gaps


def test_a_blank_result_says_why(sites, visit):
    page = visit(sites["today"])
    calc_off(page)
    put(page, "Tubing Pressure", "121")
    page.click('button[aria-label="Settings for Rolling Arithmetic Mean"]')
    page.select_option(".settings select", "30d")
    page.wait_for_selector(".applied .sig-note")
    assert page.inner_text(".applied .sig-note") == "Needs 30 days of history. This file has 20 days."


def test_cards_open_with_mouse_keyboard_and_tap(sites, visit):
    page = visit(sites["today"])
    page.wait_for_selector(".key-item")
    for target in ('[data-tip^="state:"]', '[data-tip^="limit:"]', '[data-tip="stream:TP"]'):
        page.hover(target)
        page.wait_for_selector(".card h2")
        page.mouse.move(5, 5)
        page.wait_for_selector(".card", state="detached")
        page.keyboard.press("Tab")
        page.focus(target)
        page.wait_for_selector(".card h2")
        page.keyboard.press("Escape")
        page.wait_for_selector(".card", state="detached")
        page.evaluate("document.activeElement.blur()")
    page.click('button[aria-label="Put a formula on Tubing Pressure"]')
    page.keyboard.press("ArrowDown")
    page.wait_for_selector(".card h2")
    page.wait_for_selector(".card figure svg path")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    page.wait_for_selector(".fx-menu", state="detached")

    phone = visit(sites["today"], has_touch=True, viewport={"width": 1280, "height": 800})
    phone.tap('button[aria-label="Put a formula on Tubing Pressure"]')
    phone.tap('button[aria-label="About Rolling Z-Score"]')
    phone.wait_for_selector(".card h2")
    assert "Rolling Z-Score" in phone.inner_text(".card h2")
    phone.tap('.card button:text-is("Code")')
    assert "rolling_zscore" in phone.inner_text(".card pre")
    phone.tap(".card .close")
    phone.wait_for_selector(".card", state="detached")


def test_builder_builds_saves_and_reuses(sites, visit):
    page = visit(sites["today"])
    calc_off(page)
    page.click("#btn-builder")
    page.fill("#fb-name", "Needs Attention stand-in")
    add_step(page, "A", "rolling_zscore")
    page.select_option('select[aria-label="window"]', "24h")
    add_step(page, "A", "abs")
    page.click('[data-focus="add:A"]')
    page.click('.ops button:has-text("is above")')
    add_step(page, "A", "hold_for")
    page.click('[data-focus="add:A"]')
    page.click('.ops button:has-text("AND")')
    page.wait_for_function("document.querySelectorAll('.step-side small').length === 6")
    assert "hold_for(abs(rolling_zscore(X, \"24h\"))" in page.inner_text("#fb-line") and "AND is_valid(X)" in page.inner_text("#fb-line")
    assert "row-draft" in "".join(series(page)) or "strip-draft" in series(page)

    # An error lands on the step that caused it, and the steps before it keep their pictures.
    page.evaluate("(() => { const e = document.querySelector('#fb-code .CodeMirror').CodeMirror; e.setValue(e.getValue().replace('\"30m\"', '\"7m\"')); })()")
    page.wait_for_selector(".step.bad .step-error")
    assert page.inner_text(".step.bad .step-name") == "A4"
    page.click("#fb-undo")
    page.wait_for_selector(".step.bad", state="detached")

    # Code the steps cannot show is kept, and can be brought back.
    page.evaluate("(() => { const e = document.querySelector('#fb-code .CodeMirror').CodeMirror; e.setValue(e.getValue() + 'alarm(name=\"mine\", when=A4)\\n'); })()")
    page.wait_for_selector(".hand:has-text('Edited by hand')")
    page.click("text=Go back to the steps")
    assert "alarm(" not in builder_code(page)
    page.click("text=Bring it back")
    assert "alarm(" in builder_code(page)
    page.click("text=Go back to the steps")

    page.click("#fb-save summary")
    page.fill("#fb-description", "Far from its own day average for 30 minutes")
    page.click('#fb-save button:has-text("Save to library")')
    page.wait_for_selector("#banner:has-text('Saved')")
    put(page, "Casing Pressure", "my-1", "Mine")
    assert page.locator(".applied .value").inner_text() in ("true", "false")
    page.select_option("#sel-well", "3")
    page.wait_for_function("document.querySelector('.applied .value').textContent !== '…'")
    assert page.locator(".applied .value").inner_text() in ("true", "false")


def test_steps_and_code_say_the_same_thing(sites, visit):
    """Every ready-made one-stream formula goes to steps and back, and the server gives the same answer for both."""
    page = visit(sites["today"])
    wrong = page.evaluate("""async () => {
      const L = window.FDS_LANG, token = JSON.parse(sessionStorage.getItem('fds-session')).token, call = async (p, body) => (await fetch('/sandbox/' + p + '?companyId=000', { method: body ? 'POST' : 'GET', headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })).json();
      const fns = {}; for (const f of (await call('functions')).functions) for (const n of [f.name, ...f.aliases]) fns[n] = f;
      const tags = new Set((await call('workbench')).tags.flatMap((t) => t.names)), bad = []; let n = 0;
      for (const f of (await call('formulas')).formulas.filter((x) => x.choices.includes('X') && !x.choices.some((c) => ['Y', 'B', 'G'].includes(c)))) {
        const model = L.toModel(f.code, fns, (x) => tags.has(x), { params: {} }), code = L.toCode(model, fns).code, again = L.toCode(L.toModel(code, fns, (x) => tags.has(x)), fns).code;
        if (again !== code) bad.push(f.id + ' changes when read back');
        const one = `X = TP\\nR = ${L.toFormula(model, fns)}\\noutput("r", R)`;
        const [a, b, c] = await Promise.all([f.code, code, one].map((source) => call('calculations/preview', { source, params: {}, name: 't', well: 3 })));
        if (!b.ok || !c.ok) { bad.push(f.id + ' ' + JSON.stringify((b.ok ? c : b).errors)); continue; }
        for (const other of [b, c]) if (JSON.stringify(other.outputs[0].values) !== JSON.stringify(a.outputs[0].values)) bad.push(f.id + ' gives another answer'); n += 1;
      }
      return { bad, n };
    }""")
    assert wrong["bad"] == [] and wrong["n"] >= 53  # 53 Default ones, plus the Beta ones once the server has them


def test_fits_at_1280_and_stacks_when_narrow(sites, visit):
    page = visit(sites["today"], viewport={"width": 1280, "height": 800})
    page.click("#btn-builder")
    page.wait_for_timeout(300)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.locator("#chart").bounding_box()["width"] > 400
    small = visit(sites["today"], viewport={"width": 700, "height": 900})
    assert small.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert small.locator("#chart").bounding_box()["y"] > small.locator("#streams").bounding_box()["y"] + 100


def test_wheel_zooms_until_the_chart_is_taller_than_its_panel(sites, visit):
    page = visit(sites["today"])
    calc_off(page)
    switch(page, "Tubing Pressure")
    width = f"(() => {{ const z = {CHART}.dataZoom[0]; return (z.endValue - z.startValue) / 86400000; }})()"

    def wheel(by):
        box = page.locator("#chart").bounding_box()
        page.mouse.move(box["x"] + 300, max(box["y"] + 90, 320))
        page.mouse.wheel(0, by)
        page.wait_for_timeout(400)
    wheel(-400)
    assert page.evaluate(width) < 7
    page.click('#ranges button:text-is("7d")')
    for fid in ("121", "122", "123", "124", "125", "126", "127"):
        put(page, "Tubing Pressure", fid)
    wheel(300)
    assert page.evaluate(width) == 7 and page.evaluate("document.querySelector('.left').scrollTop") > 0
    page.keyboard.down("Control")
    wheel(-400)
    page.keyboard.up("Control")
    assert page.evaluate(width) < 7


def test_a_stopped_machine_is_not_called_frozen(sites, visit):
    page = visit(sites["today"])
    page.select_option("#sel-well", "3")
    page.wait_for_timeout(600)
    calc_off(page)
    switch(page, "Engine Speed")
    page.wait_for_timeout(300)
    low = page.evaluate(f"Math.min(...{CHART}.series.find((s) => s.id === 'tag:RPM').data.map((p) => p[1]))")
    assert low == 0 and "Frozen" not in page.locator(".key-item").all_inner_texts()


def test_streams_list_does_not_scroll_sideways_on_a_touch_laptop(sites, visit):
    page = visit(sites["today"], has_touch=True, is_mobile=True, viewport={"width": 1440, "height": 900})
    assert page.evaluate("matchMedia('(pointer: coarse)').matches")
    page.add_style_tag(content="#streams-list { scrollbar-width: auto !important; } #streams-list::-webkit-scrollbar { width: 17px; }")
    put(page, "Tubing Pressure", "134")
    assert page.evaluate("(() => { const l = document.querySelector('#streams-list'); return l.scrollWidth - l.clientWidth; })()") == 0


def test_a_layout_saved_before_lanes_gets_them(sites, visit):
    page = visit(sites["today"])
    page.wait_for_function("((JSON.parse(localStorage.getItem('fds-workbench')) || {}).layout || { axes: [] }).axes.length === 3")  # the page saves a moment after drawing
    page.evaluate("""() => { const k = 'fds-workbench', s = JSON.parse(localStorage.getItem(k)); for (const a of s.layout.axes) delete a.lane; localStorage.setItem(k + '-old', JSON.stringify(s)); }""")
    page.add_init_script("const o = localStorage.getItem('fds-workbench-old'); if (o) { localStorage.setItem('fds-workbench', o); localStorage.removeItem('fds-workbench-old'); }")
    page.reload()
    page.wait_for_selector(".stream .spark path")
    page.wait_for_timeout(300)
    main = page.evaluate(f"(({{ yAxis }}) => yAxis.filter((y) => y.show && y.name).map((y) => y.gridIndex))({CHART})")
    assert len(main) == 3 and max(main.count(g) for g in main) == 2


def test_an_untouched_old_starter_is_replaced_and_edited_code_is_not(sites, visit):
    page = visit(sites["today"])
    page.wait_for_function("(JSON.parse(localStorage.getItem('fds-workbench')) || {}).source")
    new = page.evaluate("JSON.parse(localStorage.getItem('fds-workbench')).source")
    old = (Path(__file__).parent / "old_starter.txt").read_text(encoding="utf-8")
    page.add_init_script("const o = sessionStorage.getItem('put'); if (o) { const s = JSON.parse(localStorage.getItem('fds-workbench')); s.source = o; localStorage.setItem('fds-workbench', JSON.stringify(s)); sessionStorage.removeItem('put'); }")
    for put_back, expect in ((old, new), (old + "# mine\n", old + "# mine\n")):
        page.evaluate("(x) => sessionStorage.setItem('put', x)", put_back)
        page.reload()
        page.wait_for_selector(".stream .spark path")
        assert page.evaluate("document.querySelector('#editor .CodeMirror').CodeMirror.getValue()") == expect


def readings(name, well):
    return np.asarray(WellData(server.field, well).alias(name).full(N), dtype=float)


def own_normal(values):
    """Normal and SD from the 7 days before the last reading, worked out here with numpy rather than with the page's code."""
    known = values[:-1][-672:]
    low, middle, high = np.quantile(known[~np.isnan(known)], [0.16, 0.5, 0.84])
    return middle, (high - low) / 2


def put_on(page, title, fid):
    page.click(f'button[aria-label="Put a formula on {title}"]')
    page.click(f'[data-fx="{fid}"]')
    page.wait_for_function("(id) => (JSON.parse(localStorage.getItem('fds-workbench')).layout.applied || []).some((a) => a.fid === id && Object.keys(a.params).length)", arg=fid)
    return applied(page)[-1]["params"]


def applied(page):
    return page.evaluate("JSON.parse(localStorage.getItem('fds-workbench')).layout.applied")


def test_flat_limits_start_from_the_streams_own_normal(sites, visit):
    page = visit(sites["today"])
    middle, sd = own_normal(readings("CP", 1))
    for fid, signs in {"161": {"High limit": 3}, "162": {"Low limit": -3}, "163": {"Low limit": -3, "High limit": 3}, "164": {"Low limit": -3, "High limit": 3}, "165": {"High limit": 3},
                       "166": {"Low limit": -3}, "167": {"High limit": 3, "Low limit": 2}, "168": {"Low limit": -3, "High limit": -2}}.items():
        params = put_on(page, "Casing Pressure", fid)
        assert set(params) == set(signs), fid
        for label, n in signs.items():
            assert params[label] == pytest.approx(middle + n * sd, abs=0.06 * sd), (fid, label)


def test_started_limits_follow_the_well_until_they_are_edited(sites, visit):
    page = visit(sites["today"])
    first = put_on(page, "Casing Pressure", "161")["High limit"]
    page.select_option("#sel-well", "3")
    page.wait_for_function("(was) => JSON.parse(localStorage.getItem('fds-workbench')).layout.applied[0].params['High limit'] !== was", arg=first)
    middle, sd = own_normal(readings("CP", 3))
    assert applied(page)[0]["params"]["High limit"] == pytest.approx(middle + 3 * sd, abs=0.06 * sd)
    page.click('button[aria-label="Settings for High Threshold"]')
    box = page.locator(".settings input[type=number]")
    box.fill("500")
    box.press("Tab")
    page.wait_for_function("JSON.parse(localStorage.getItem('fds-workbench')).layout.applied[0].params['High limit'] === 500")
    page.select_option("#sel-well", "1")
    page.wait_for_function("JSON.parse(localStorage.getItem('fds-workbench')).well === 1")
    page.wait_for_timeout(500)
    assert applied(page)[0]["params"]["High limit"] == 500
    page.click(".settings button:has-text('Use ')")
    page.wait_for_function("JSON.parse(localStorage.getItem('fds-workbench')).layout.applied[0].params['High limit'] !== 500")
    assert applied(page)[0]["params"]["High limit"] == first


def test_177_goes_in_the_code_with_its_own_limit(sites, visit):
    page = visit(sites["today"])
    page.click("#btn-code")
    page.click("#right-tabs button:has-text('Formula library')")
    page.fill("#tab-library input[type=search]", "Rapid Pressure Differential")
    page.click("#tab-library .item button:text-is('Add to code')")
    page.wait_for_function("document.querySelector('#editor .CodeMirror').CodeMirror.getValue().includes('Largest hourly change')")
    code = page.evaluate("document.querySelector('#editor .CodeMirror').CodeMirror.getValue()")
    dp = readings("TP", 1) - readings("CP", 1)
    middle, sd = own_normal(np.r_[[np.nan] * 4, dp[4:] - dp[:-4]])
    assert float(re.search(r'parameter\("Largest hourly change", ([\d.]+)', code)[1]) == pytest.approx(abs(middle) + 3 * sd, abs=0.06 * sd)


def test_sd_limits_also_show_in_psi(sites, visit):
    page = visit(sites["today"])
    page.click("#btn-code")
    page.click("text=Calculation in the code panel") if not page.locator("#params input").count() else None
    page.wait_for_function("document.querySelector('#params').textContent.includes('1 SD of DP is')")
    sd = own_normal(readings("TP", 1) - readings("CP", 1))[1]
    assert float(re.search(r"SD = ([\d.]+) psi", page.inner_text("#params"))[1]) == pytest.approx(3 * sd, rel=0.02)


# ---------------------------------------------------------------- the agreed backend, by stand-in

def test_default_beta_and_mine_stay_apart(sites, visit):
    page = visit(sites["agreed"])
    page.click('button[aria-label="Put a formula on Tubing Pressure"]')
    found = {}
    for library in ("Default", "Beta", "Mine"):
        page.click(f'.fx-menu .seg button:has-text("{library}")')
        found[library] = set(page.evaluate("[...document.querySelectorAll('[data-fx]')].map((x) => x.dataset.fx)"))
    assert len(found["Default"]) == 60 and found["Beta"] == {"B03", "B05", "B08"} and not any(x.startswith("B") for x in found["Default"] | found["Mine"])


def test_a_beta_formula_opens_on_its_own_stream_and_well(sites, visit):
    page = visit(sites["agreed"])
    page.click("#btn-formulas")
    page.click('.fx-menu .seg button:has-text("Beta")')
    page.click('[data-tip-open^="formula:B03"]')
    page.wait_for_selector(".card figure")
    page.click('.card button:text-is("Code")')
    assert page.locator(".codes [role=tab]").all_inner_texts() == ["Formula", "Python", "Endpoint", "SQL"]
    page.click('.codes [role=tab]:text-is("Python")')
    assert "Needs numpy." in page.inner_text(".codes")
    page.keyboard.press("Escape")
    page.click('[data-fx="B03"]')
    page.wait_for_selector(".applied .beta")
    assert page.input_value("#sel-well") == "3" and page.locator(".applied .value").inner_text() != "error"


def test_live_feed_carries_on_after_a_drop(sites, visit):
    page = visit(sites["agreed"])
    assert "Text alerts Draft" in page.inner_text("#services")
    page.click("#btn-play")
    page.wait_for_selector(".live-live")
    page.wait_for_function("(() => { const t = document.querySelector('#replay-at').value; return Number(t) > 20; })()", timeout=20000)
    page.wait_for_timeout(2500)
    asked = sites["stand_in"].state.asked
    assert len(asked) >= 2 and asked[1] == asked[0] + 8 * STEP * 1000  # came back right after the last reading it had
    page.click("#btn-play")
    assert page.inner_text("#mode") == "PAUSED"

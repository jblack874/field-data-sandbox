"""Switching between Operations and Finance when something goes wrong half way, in a real browser."""
import json
import re

import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

import app as server  # noqa: E402
from test_market import save  # noqa: E402
from test_page_browser import CHART, browser, calc_off, series, sites, switch, visit  # noqa: E402, F401
from test_page_finance import finance, ready, shelf  # noqa: E402, F401

CODE = "document.querySelector('#editor .CodeMirror').CodeMirror.getValue()"


@pytest.fixture(autouse=True)
def prices(shelf):
    save(shelf)


def side(page):
    return page.inner_text('#mode-switch button[aria-pressed="true"]')


def press(page, name):
    page.click(f'#mode-switch button:text-is("{name}")')


def saved(page):
    page.wait_for_timeout(500)  # the page saves a moment after drawing
    return json.loads(page.evaluate("localStorage.getItem('fds-workbench')"))


def sign_in(page):
    page.fill("#auth-user", "demo")
    page.fill("#auth-pass", "demo")
    page.click("#auth-form button")
    page.wait_for_selector("#app:not([hidden])")


def start_on(page, name):
    """Stand on one side with one stream on, the third well or daily bars open, and code of Joe's own in the editor."""
    if name == "Finance":
        finance(page)
        ready(page)
        page.click('#interval button:text-is("Daily")')
        page.wait_for_selector('#interval button[aria-pressed="true"]:text-is("Daily")')
        text, stream = 'output("mine", MSFT - AMZN)\n', "SPY"
    else:
        page.select_option("#sel-well", "3")
        text, stream = 'output("mine", TP - CP)\n', "Flow Rate"
    page.wait_for_timeout(600)
    page.evaluate("(t) => document.querySelector('#editor .CodeMirror').CodeMirror.setValue(t)", text)
    page.wait_for_function(f"{CHART}.series.some((s) => s.id === 'out:mine')")
    switch(page, stream)
    page.wait_for_function(f"{CHART}.series.some((s) => s.id === '{'tag:SPY' if name == 'Finance' else 'tag:Q'}')")
    return text


def same_as_before(page, name, text):
    assert side(page) == name and page.evaluate(CODE) == text
    if name == "Finance":
        assert page.inner_text('#interval button[aria-pressed="true"]') == "Daily" and not page.is_visible("#sel-well")
    else:
        assert page.input_value("#sel-well") == "3" and not page.is_visible("#interval")
    page.wait_for_function(f"{CHART}.series.some((s) => s.id === '{'tag:SPY' if name == 'Finance' else 'tag:Q'}')")
    names = page.locator(".stream .name").all_inner_texts()
    assert ("NVDA" in names) == (name == "Finance") and ("Tubing Pressure" in names) == (name == "Operations")
    kept = saved(page)
    assert kept["mode"] == ("finance" if name == "Finance" else "ops") and (kept["finance"] if name == "Finance" else kept)["source"] == text


WAYS = [("Operations", "Finance"), ("Finance", "Operations")]


@pytest.mark.parametrize("here, there", WAYS)
def test_a_server_restart_during_a_switch_comes_back_to_the_side_you_left(sites, visit, here, there):
    page = visit(sites["today"])
    text = start_on(page, here)
    forget_sign_ins()
    press(page, there)
    page.wait_for_selector("#auth:not([hidden])")
    assert "Your session ended" in page.inner_text("#banner")
    sign_in(page)
    page.wait_for_selector(".stream .spark path")
    same_as_before(page, here, text)
    page.reload()
    page.wait_for_selector(".stream .spark path")
    same_as_before(page, here, text)
    press(page, there)
    page.wait_for_selector(f'#mode-switch button[aria-pressed="true"]:text-is("{there}")')
    page.wait_for_function(f"{CHART}.series.length > 0 || document.querySelectorAll('.stream .spark path').length > 0")
    assert page.evaluate(CODE) != text


def forget_sign_ins():
    """What a restart does to everyone signed in."""
    server.tokens.clear()


def test_signing_out_and_in_again_fills_the_streams_list(sites, visit):
    page = visit(sites["today"])
    text = start_on(page, "Operations")
    page.click("#btn-signout")
    sign_in(page)
    page.wait_for_selector(".stream .spark path")
    same_as_before(page, "Operations", text)


@pytest.mark.parametrize("path", ["**/sandbox/market?*", "**/sandbox/calculations/preview*", "**/sandbox/market/series*"])
def test_finance_failing_once_goes_back_and_the_next_click_works(sites, visit, path):
    page = visit(sites["today"])
    finance(page)
    ready(page)
    switch(page, "NVDA")  # so there is a line to fetch when it opens again
    page.wait_for_function(f"{CHART}.series.some((s) => s.id === 'tag:NVDA')")
    press(page, "Operations")
    page.wait_for_selector('#mode-switch button[aria-pressed="true"]:text-is("Operations")')
    page.wait_for_function(f"{CHART}.series.some((s) => s.id.startsWith('out:'))")
    text = start_on(page, "Operations")
    page.route(path, lambda r: r.fulfill(status=500, json={"detail": "The price file is locked."}), times=1)
    press(page, "Finance")
    page.wait_for_function("document.querySelector('#banner').textContent.startsWith('Finance could not be opened. The price file is locked.')")
    same_as_before(page, "Operations", text)
    press(page, "Finance")
    page.wait_for_selector('#mode-switch button[aria-pressed="true"]:text-is("Finance")')
    ready(page)
    page.wait_for_selector("#banner", state="hidden")
    assert "TP" not in page.evaluate(CODE)


@pytest.mark.parametrize("path", ["**/sandbox/calculations/preview*", "**/sandbox/series*"])
def test_operations_failing_once_goes_back_and_the_next_click_works(sites, visit, path):
    page = visit(sites["today"])
    page.wait_for_selector(".stream .spark path")
    switch(page, "Battery")
    page.wait_for_function(f"{CHART}.series.some((s) => s.id === 'tag:VB')")
    text = start_on(page, "Finance")
    page.route(path, lambda r: r.abort(), times=1)
    press(page, "Operations")
    page.wait_for_function("document.querySelector('#banner').textContent.startsWith('Operations could not be opened. The server did not answer.')")
    same_as_before(page, "Finance", text)
    press(page, "Operations")
    page.wait_for_selector('#mode-switch button[aria-pressed="true"]:text-is("Operations")')
    page.wait_for_function(f"{CHART}.series.some((s) => s.id === 'tag:VB')")
    assert "TP - CP" in page.evaluate(CODE)


def test_the_last_click_wins_while_a_side_is_loading(sites, visit):
    page = visit(sites["today"])
    text = start_on(page, "Operations")
    held = []
    page.route("**/sandbox/market?*", lambda r: held.append(r), times=1)
    press(page, "Finance")
    page.wait_for_timeout(300)
    press(page, "Operations")
    held[0].continue_()
    page.wait_for_timeout(600)
    same_as_before(page, "Operations", text)


def test_opening_on_finance_with_no_answer_falls_back_and_keeps_its_code(sites, visit):
    page = visit(sites["today"])
    text = start_on(page, "Finance")
    saved(page)
    page.route("**/sandbox/market?*", lambda r: r.fulfill(status=500, json={"detail": "Try later."}))
    page.reload()
    page.wait_for_function("document.querySelector('#banner').textContent.startsWith('Finance could not be opened. Try later.')")
    assert side(page) == "Operations" and "Tubing Pressure" in page.locator(".stream .name").all_inner_texts()
    assert saved(page)["finance"]["source"] == text
    page.unroute("**/sandbox/market?*")
    press(page, "Finance")
    page.wait_for_selector('#mode-switch button[aria-pressed="true"]:text-is("Finance")')
    page.wait_for_function(f"{CHART}.series.some((s) => s.id === 'tag:SPY')")
    same_as_before(page, "Finance", text)


def broken(page, change):
    """Put a browser in the state the old bug left: Finance holding a copy of Operations."""
    page.wait_for_function("(JSON.parse(localStorage.getItem('fds-workbench')) || {}).source")
    old = saved(page)
    old["finance"] = {k: old[k] for k in ("source", "name", "params", "calc", "savedSource", "layout", "calcOn", "view")} | {"well": "hourly"}
    change(old["finance"])
    old["mode"] = "finance"
    page.add_init_script("const o = sessionStorage.getItem('put'); if (o) { localStorage.setItem('fds-workbench', o); sessionStorage.removeItem('put'); }")
    page.evaluate("(x) => sessionStorage.setItem('put', x)", json.dumps(old))
    page.reload()
    ready(page)
    return old


def test_a_broken_browser_is_repaired(sites, visit):
    page = visit(sites["today"])
    old = broken(page, lambda f: None)
    assert "Pressure watch" == old["finance"]["name"] and "TP - CP" in old["finance"]["source"]
    assert page.evaluate(CODE).startswith("# Write a calculation on prices") and page.input_value("#calc-name") == ""
    assert "not defined" not in page.inner_text("#app")
    assert saved(page)["source"] == old["source"]  # Operations keeps its own


@pytest.mark.parametrize("change", [lambda f: f.update(source=f["source"] + "# mine\n"), lambda f: f.update(params={"Watch enter": 3.5})])
def test_code_joe_edited_is_never_replaced(sites, visit, change):
    page = visit(sites["today"])
    old = broken(page, change)
    assert page.evaluate(CODE) == old["finance"]["source"] and saved(page)["finance"]["params"] == old["finance"]["params"]


def add_to_code(page, fid):
    if not page.is_visible("#panel-code"):
        page.click("#btn-code")
    page.click('#right-tabs button:text-is("Formula library")')
    name, library = page.evaluate("async (id) => { const s = JSON.parse(sessionStorage.getItem('fds-session')); const r = await fetch('/sandbox/formulas?companyId=000', { headers: { Authorization: `Bearer ${s.token}` } }); const f = (await r.json()).formulas.find((x) => x.id === id); return [f.name, f.library]; }", fid)
    page.click(f'#tab-library .seg button:has-text("{library}")')
    page.fill("#tab-library input[type=search]", name)
    page.locator("#tab-library .item").filter(has_text=f"{fid} {name}").locator('button:text-is("Add to code")').click()
    page.wait_for_function(f"(n) => {CODE}.includes(n)", arg=f"# {fid} {name}")
    page.wait_for_timeout(900)
    return page.evaluate(CODE)


def test_add_to_code_on_finance_uses_a_stock(sites, visit):
    page = visit(sites["today"])
    finance(page)
    ready(page)
    code = add_to_code(page, "B31")
    assert "X = NVDA  # change NVDA to any stock" in code and "TP" not in code
    assert not page.inner_text("#problems")
    page.evaluate("document.querySelector('#editor .CodeMirror').CodeMirror.setValue('')")
    switch(page, "XOM")
    code = add_to_code(page, "B38")
    assert re.search(r"^X = XOM ", code, re.M) and re.search(r"^Y = NVDA ", code, re.M) and not page.inner_text("#problems")
    page.evaluate("document.querySelector('#editor .CodeMirror').CodeMirror.setValue('')")
    switch(page, "SPY")
    code = add_to_code(page, "B38")
    assert re.search(r"^X = XOM ", code, re.M) and re.search(r"^Y = SPY ", code, re.M) and not page.inner_text("#problems")
    page.evaluate("document.querySelector('#editor .CodeMirror').CodeMirror.setValue('')")
    limit = re.search(r'parameter\("High limit", ([\d.]+)', add_to_code(page, "161"))
    assert float(limit[1]) != 200 and not page.inner_text("#problems")


def test_add_to_code_on_operations_is_as_it_was(sites, visit):
    page = visit(sites["today"])
    code = add_to_code(page, "B38")
    assert "X = TP  # change TP to any measurement" in code and "Y = CP  # change CP to any measurement" in code
    assert not page.inner_text("#problems")

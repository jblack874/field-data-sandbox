"""The Finance side of the Workbench in a real browser, on made-up prices."""
import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from calc import market  # noqa: E402
from test_market import save  # noqa: E402
from test_page_browser import CHART, add_step, browser, calc_off, put, series, sites, switch, visit  # noqa: E402, F401


@pytest.fixture(scope="module")
def shelf(tmp_path_factory):
    """An empty prices folder, and a way to fill it."""
    kept, market.FOLDER = market.FOLDER, tmp_path_factory.mktemp("prices")
    yield market.FOLDER
    market.FOLDER = kept


def finance(page):
    page.click('#mode-switch button:text-is("Finance")')
    page.wait_for_selector('#mode-switch button[aria-pressed="true"]:text-is("Finance")')


def ready(page):
    page.wait_for_function("document.querySelectorAll('.stream .spark path').length === 6")


def test_with_no_prices_it_says_so_and_then_picks_them_up(sites, visit, shelf):
    page = visit(sites["today"])
    finance(page)
    page.wait_for_selector("#market-empty h2")
    assert "fetch_prices.py" in page.inner_text("#market-empty pre") and not page.is_visible("#chart")
    page.click('#mode-switch button:text-is("Operations")')
    page.wait_for_selector("#market-empty", state="hidden")
    page.wait_for_selector(".stream .spark path")
    assert page.is_visible("#chart")
    finance(page)
    save(shelf)
    page.click('#market-empty button:text-is("Check again")')
    ready(page)
    assert page.is_visible("#chart")


def test_joes_four_formulas_builder_and_mine(sites, visit, shelf):
    save(shelf)
    page = visit(sites["today"])
    finance(page)
    ready(page)
    assert page.locator(".stream .name").all_inner_texts()[1:] == ["NVDA", "MSFT", "AMZN", "TSLA", "XOM", "SPY"]
    switch(page, "NVDA")
    for fid in ("B01", "B02", "B31", "B33"):
        put(page, "NVDA", fid, "Beta")
    values = page.locator(".applied .value").all_inner_texts()
    assert len(values) == 4 and not {"error", "blank"} & set(values)

    # The axis, the hover box and the CSV show real market times.
    shown = page.evaluate(f"(() => {{ const x = {CHART}.xAxis.at(-1).axisLabel.formatter, z = {CHART}.dataZoom[0]; return [x(z.startValue), x(z.endValue)]; }})()")
    assert all(s.startswith("2026-") for s in shown) and shown[1] == "2026-12-30"
    box = page.locator("#chart").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 120)
    page.wait_for_selector(".tip strong")
    assert page.inner_text(".tip strong")[10:] in {f" {h:02d}:30" for h in range(9, 16)}
    with page.expect_download() as got:
        page.select_option("#sel-csv", "all")
    rows = open(got.value.path(), encoding="utf-8").read().splitlines()
    assert rows[0].startswith("New York time,NVDA (USD)") and rows[1].startswith("2025-01-02 09:30,")

    page.click('button[aria-label="Settings for Distance"]')
    page.click('.settings button:text-is("Open in builder")')
    page.wait_for_selector("#panel-builder .step-side small")
    assert page.input_value("#fb-stream") == "NVDA" and "672 bars" in page.inner_text("#fb-say")
    add_step(page, "A", "abs")
    page.fill("#fb-name", "Price distance")
    page.wait_for_timeout(700)
    page.click("#fb-save summary")
    page.fill("#fb-description", "How far from usual, either way")
    page.click('#fb-save button:has-text("Save to library")')
    page.wait_for_selector("#banner:has-text('Saved')")

    page.click('#mode-switch button:text-is("Operations")')
    page.wait_for_function("document.querySelectorAll('.stream .spark path').length > 20")
    calc_off(page)
    fid = page.evaluate("(async () => (await (await fetch('/sandbox/formulas?companyId=000', { headers: { Authorization: 'Bearer ' + JSON.parse(sessionStorage.getItem('fds-session')).token } })).json()).formulas.at(-1).id)()")
    put(page, "Tubing Pressure", fid, "Mine")
    assert page.locator(".applied .value").inner_text() not in ("error", "blank")


def test_each_side_comes_back_as_it_was_left(sites, visit, shelf):
    save(shelf)
    page = visit(sites["today"])
    calc_off(page)
    switch(page, "Flow Rate")
    finance(page)
    ready(page)
    switch(page, "SPY")
    page.click('#interval button:text-is("Daily")')
    page.wait_for_function("document.querySelector('#interval button[aria-pressed=true]').textContent === 'Daily'")
    page.wait_for_timeout(500)
    assert "tag:SPY" in series(page) and not any("tag:Q" in s for s in series(page))
    page.click('#mode-switch button:text-is("Operations")')
    page.wait_for_function(f"{CHART}.series.some((s) => s.id === 'tag:Q')")
    assert "tag:SPY" not in series(page)
    page.click('#mode-switch button:text-is("Finance")')
    page.wait_for_function(f"{CHART}.series.some((s) => s.id === 'tag:SPY')")
    page.wait_for_timeout(600)
    page.reload()
    page.wait_for_function("window.echarts && document.querySelector('#chart canvas') && document.querySelectorAll('.stream.on').length === 1")
    assert page.locator(".stream.on .name").inner_text() == "SPY"
    assert page.inner_text('#interval button[aria-pressed="true"]') == "Daily"


def test_finance_hides_what_needs_field_tags(sites, visit, shelf):
    save(shelf)
    page = visit(sites["today"])
    finance(page)
    ready(page)
    assert "All wells" not in page.inner_text("#left-tabs") and not page.is_visible("#well-label")
    assert "Real prices" in page.inner_text("#data-badge")
    if not page.is_visible("#panel-code"):
        page.click("#btn-code")
    assert "Tubing" not in page.evaluate("document.querySelector('#editor .CodeMirror').CodeMirror.getValue()")
    page.click('#right-tabs button:text-is("Formula library")')
    for library in ("Default", "Beta"):
        page.click(f'#tab-library .seg button:has-text("{library}")')
        text = page.inner_text("#tab-library")
        assert not any(x in text for x in ("B28 ", "B29 ", "001 Tubing")), library
    page.click('button[aria-label="Put a formula on NVDA"]')
    page.click('.fx-menu .seg button:has-text("Beta")')
    page.click('[data-tip-open^="formula:B31"]')
    page.wait_for_selector(".card dl")
    card = page.inner_text(".card")
    assert "set point" in card and "672" in card and "days" not in card
    page.keyboard.press("Escape")
    assert "40 bars by the usual step over 672 bars" in page.inner_text(".fx-list")


def test_operations_cards_do_not_talk_about_prices(sites, visit, shelf):
    page = visit(sites["today"])
    page.click('button[aria-label="Put a formula on Tubing Pressure"]')
    page.click('.fx-menu .seg button:has-text("Beta")')
    page.click('[data-tip-open^="formula:B31"]')
    page.wait_for_selector(".card dl")
    assert "set point" not in page.inner_text(".card") and "bars" not in page.inner_text(".card p")

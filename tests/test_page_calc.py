"""Calculated streams and formulas on two streams, by clicking only, on the real backend."""
import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from test_market import save as save_prices  # noqa: E402
from test_page_browser import browser, calc_off, sites, visit  # noqa: E402, F401
from test_page_finance import finance, ready, shelf  # noqa: E402, F401


def two(page, title, fid, second, library="Beta"):
    """Put a formula on a stream, and pick its second stream when asked."""
    had = page.locator(".applied").count()
    page.click(f'button[aria-label="Put a formula on {title}"]')
    page.click(f'.fx-menu .seg button:has-text("{library}")')
    page.click(f'[data-fx="{fid}"]')
    if second:
        page.wait_for_selector(f'dialog [data-second="{second}"]')
        assert page.locator("dialog [data-second]").count() > 1
        page.click(f'dialog [data-second="{second}"]')
    page.wait_for_function("(n) => document.querySelectorAll('.applied').length === n", arg=had + 1)
    settled(page)


def settled(page):
    page.wait_for_function("document.querySelectorAll('.applied .value').length && ![...document.querySelectorAll('.applied .value')].some((x) => x.textContent === '…')")


def save_as(page, formula, name):
    if not page.locator(f'button[aria-label="Settings for {formula}"][aria-expanded="true"]').count():
        page.click(f'button[aria-label="Settings for {formula}"]')
    page.click('.settings button:text-is("Save as stream")')
    page.fill("dialog input", name)
    page.click('dialog button:text-is("Save stream")')
    page.wait_for_selector(f'button[aria-label="Draw {name}"][aria-checked="true"]')
    page.wait_for_selector("dialog[open]", state="detached")


def drop(page, name):
    page.click(f'button[aria-label="Delete {name}"]')
    page.click('dialog button:text-is("Continue")')


def test_leftover_saved_then_pseudo_rsi_on_it_then_edit_and_delete(sites, visit):
    page = visit(sites["today"])
    calc_off(page)
    assert "Calculated" in page.inner_text("#streams-list")
    assert not page.locator('button[aria-label="Edit DP"], button[aria-label="Delete DP"]').count()
    title = page.locator('[data-tip="stream:BT_SLUG_TP"]').inner_text()
    two(page, title, "B38", "BT_SLUG_CP")
    assert page.locator(".applied .value").inner_text() not in ("error", "blank")
    save_as(page, "Leftover", "SLUG_LEFT")

    two(page, "SLUG_LEFT", "B34", None)
    values = page.locator(".applied .value").all_inner_texts()
    assert len(values) == 2 and not {"error", "blank"} & set(values)
    save_as(page, "Pseudo-RSI", "SLUG_RSI")

    page.hover('[data-tip="stream:SLUG_RSI"]')
    page.wait_for_selector(".card h2")
    card = page.inner_text(".card")
    assert "SLUG_LEFT" in card and "BT_SLUG_TP" in card and "BT_SLUG_CP" in card
    page.mouse.move(900, 500)

    drop(page, "SLUG_LEFT")
    page.wait_for_function("document.querySelector('#banner').textContent.includes('SLUG_LEFT is used by')")
    assert page.inner_text("#banner").strip() == "SLUG_LEFT is used by SLUG_RSI. Change those first."
    assert page.locator('button[aria-label="Draw SLUG_LEFT"]').count() == 1

    page.click('button[aria-label="Edit SLUG_RSI"]')
    page.wait_for_selector('#panel-builder button:text-is("Save changes to SLUG_RSI")')
    old = page.evaluate("document.querySelector('#fb-code .CodeMirror').CodeMirror.getValue()")
    assert "SLUG_LEFT" in old and "pseudo_rsi" in old
    page.evaluate("(c) => document.querySelector('#fb-code .CodeMirror').CodeMirror.setValue(c)", old.replace("pseudo_rsi(X)", "pseudo_rsi(X, 21)"))
    page.wait_for_timeout(900)
    with page.expect_response(lambda r: r.request.method == "PUT" and "/sandbox/streams/SLUG_RSI" in r.url) as put:
        page.click('#panel-builder button:text-is("Save changes to SLUG_RSI")')
    assert put.value.ok and "21" in put.value.json()["source"]
    page.wait_for_function("document.querySelector('#banner').textContent.includes('Changed SLUG_RSI')")

    drop(page, "SLUG_RSI")
    page.wait_for_selector('button[aria-label="Draw SLUG_RSI"]', state="detached")
    drop(page, "SLUG_LEFT")
    page.wait_for_selector('button[aria-label="Draw SLUG_LEFT"]', state="detached")


def test_the_same_on_finance(sites, visit, shelf):
    save_prices(shelf)
    page = visit(sites["today"])
    finance(page)
    ready(page)
    two(page, "XOM", "B38", "SPY")
    assert page.locator(".applied .value").inner_text() not in ("error", "blank")
    save_as(page, "Leftover", "XOM_LEFT")
    two(page, "XOM_LEFT", "B34", None)
    values = page.locator(".applied .value").all_inner_texts()
    assert len(values) == 2 and not {"error", "blank"} & set(values)
    save_as(page, "Pseudo-RSI", "XOM_RSI")
    page.click('#interval button:text-is("Daily")')
    page.wait_for_selector('#interval button[aria-pressed="true"]:text-is("Daily")')
    page.wait_for_selector('button[aria-label="Draw XOM_RSI"][aria-checked="true"]')
    settled(page)
    assert not {"error", "blank"} & set(page.locator(".applied .value").all_inner_texts())
    page.click('#mode-switch button:text-is("Operations")')
    page.wait_for_selector('button[aria-label="Draw DP"], button[aria-label="Draw Tubing Pressure"]')
    assert not page.locator('button[aria-label="Draw XOM_LEFT"]').count()  # each side lists its own
    finance(page)
    for name in ("XOM_RSI", "XOM_LEFT"):
        page.wait_for_selector(f'button[aria-label="Delete {name}"]')
        drop(page, name)
        page.wait_for_selector(f'button[aria-label="Draw {name}"]', state="detached")


def test_two_stream_formulas_are_in_both_menus(sites, visit, shelf):
    save_prices(shelf)
    page = visit(sites["today"])
    page.click('button[aria-label="Put a formula on Tubing Pressure"]')
    page.click('.fx-menu .seg button:has-text("Beta")')
    assert all(page.locator(f'[data-fx="{f}"]').count() for f in ("B36", "B37", "B38", "B28"))
    page.keyboard.press("Escape")
    finance(page)
    ready(page)
    page.click('button[aria-label="Put a formula on XOM"]')
    page.click('.fx-menu .seg button:has-text("Beta")')
    assert all(page.locator(f'[data-fx="{f}"]').count() for f in ("B36", "B37", "B38"))
    assert not page.locator('[data-fx="B28"], [data-fx="B29"]').count()


def test_a_taken_name_and_the_builder(sites, visit):
    page = visit(sites["today"])
    two(page, "Tubing Pressure", "B31", None)
    page.click('button[aria-label="Settings for Distance"]')
    page.click('.settings button:text-is("Save as stream")')
    page.fill("dialog input", "DP")
    page.click('dialog button:text-is("Save stream")')
    page.wait_for_function("document.querySelector('dialog .step-error').textContent.includes('already in use')")
    page.fill("dialog input", "1 bad")
    page.click('dialog button:text-is("Save stream")')
    assert "starting with a letter" in page.inner_text("dialog .step-error")
    page.click('dialog button:text-is("Cancel")')

    page.click('.settings button:text-is("Open in builder")')
    page.wait_for_selector('#fb-stream-save button:text-is("Save as stream")')
    page.wait_for_timeout(600)
    page.click('#fb-stream-save button:text-is("Save as stream")')
    page.fill("dialog input", "TP_FAR")
    page.click('dialog button:text-is("Save stream")')
    page.wait_for_selector('button[aria-label="Draw TP_FAR"][aria-checked="true"]')
    page.wait_for_selector('#fb-stream-save button:text-is("Save changes to TP_FAR")')
    drop(page, "TP_FAR")
    page.wait_for_selector('button[aria-label="Draw TP_FAR"]', state="detached")

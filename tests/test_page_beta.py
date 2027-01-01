"""The Workbench page on the real Beta backend, in a real browser. No stand-ins.

Needs the same two installs as test_page_browser.py and is skipped without them.
"""
import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from test_page_browser import CHART, browser, calc_off, put, series, sites, switch, visit  # noqa: E402, F401


def test_every_stream_gets_a_signal_word(sites, visit):
    """One stream the signal rule refuses used to blank the dots of all of them."""
    page = visit(sites["today"])
    page.wait_for_function("document.querySelectorAll('.stream .sig').length > 30")
    page.wait_for_function("!document.querySelector('.stream .sig-none')", timeout=10000)
    assert "Beta test bench" in page.inner_text("#streams-list")


def test_a_tripped_compressor_is_not_a_frozen_sensor(sites, visit):
    page = visit(sites["today"])
    words = page.evaluate("""async () => {
      const token = JSON.parse(sessionStorage.getItem('fds-session')).token, source = 'output("old", signal_status(RPM, False))\\noutput("new", signal_status(RPM, False, running=UNIT == "RUNNING"))\\noutput("word", signal_status(UNIT, False))';
      const got = await (await fetch('/sandbox/calculations/preview?companyId=000', { method: 'POST', headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: JSON.stringify({ source, params: {}, name: 't', well: 1 }) })).json();
      return got.outputs.map((o) => [...new Set(o.values)].sort());
    }""")
    assert words == [["FROZEN", "LIVE"], ["LIVE"], ["LIVE"]]


def test_beta_formulas_draw_from_the_menu_with_all_four_code_tabs(sites, visit):
    page = visit(sites["today"])
    calc_off(page)
    for fid in ("B01", "B02", "B04"):
        put(page, "Tubing Pressure", fid, "Beta")
    values = page.locator(".applied .value").all_inner_texts()
    assert len(values) == 3 and not {"error", "blank", "…"} & set(values)
    page.locator(".applied .name", has_text="Resistance Band").click()
    page.click('.card button:text-is("Code")')
    assert page.locator(".codes [role=tab]").all_inner_texts() == ["Formula", "Python", "Endpoint", "SQL"]


def test_a_test_bench_stream_draws(sites, visit):
    page = visit(sites["today"])
    calc_off(page)
    switch(page, "BT_HARD_DROP")
    page.wait_for_function(f"{CHART}.series.some((s) => s.id === 'tag:BT_HARD_DROP' && s.data.length > 100)")
    assert "tag:BT_HARD_DROP" in series(page)


def test_play_as_live_uses_the_real_feed(sites, visit):
    page = visit(sites["today"])
    asked = []
    page.on("request", lambda r: asked.append(r.url) if "/sandbox/stream" in r.url else None)
    page.click("#btn-play")
    page.wait_for_function("document.querySelector('#live') && /^Live/.test(document.querySelector('#live').innerText.trim())", timeout=15000)
    assert asked
    assert "SQLite" in page.inner_text("#services")
    page.click("#btn-play")

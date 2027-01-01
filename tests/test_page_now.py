"""Live now, in a real browser, fed by the real worker writing to its own temporary database."""
import threading
import time

import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

import app as server  # noqa: E402
from live.worker import Worker  # noqa: E402
from test_page_browser import browser, calc_off, sites, switch, visit  # noqa: E402, F401

CHART = "echarts.getInstanceByDom(document.querySelector('#now-chart')).getOption()"


class Running:
    """The worker, caught up to now and then ticking once a second, until it is paused."""

    def __init__(self, path):
        self.stop, self.paused = threading.Event(), threading.Event()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self.run, args=(path,), daemon=True)
        self.thread.start()
        assert self.ready.wait(30)

    def run(self, path):
        now = int(time.time()) * 1000
        with Worker(path, now - 150_000) as worker:  # SQLite wants one thread to open and write it
            worker.tick(now)
            self.ready.set()
            while not self.stop.wait(0.25):
                if not self.paused.is_set():
                    worker.tick(int(time.time()) * 1000)

    def end(self):
        self.stop.set()
        self.thread.join(10)


@pytest.fixture
def worker(sites):
    running = Running(server.USERDATA / "live.db")
    yield running
    running.end()


def live(page):
    page.click('#time-mode button:text-is("Live now")')


def points(page, name):
    return page.evaluate(f"{CHART}.series.find((s) => s.id === '{name}').data")


def test_it_says_how_to_start_the_worker_when_none_runs(sites, visit):
    assert not (server.USERDATA / "live.db").exists()
    page = visit(sites["today"])
    live(page)
    page.wait_for_selector("#now-note pre")
    assert "start_beta.py" in page.inner_text("#now-note") and page.inner_text("#now-mode") == "NOT LIVE"
    page.click('#time-mode button:text-is("History")')
    page.wait_for_selector("#now", state="hidden")
    assert page.is_visible("#chart")


def test_readings_arrive_at_their_own_pace_and_stay_apart_from_replay(sites, visit, worker):
    page = visit(sites["today"])
    calc_off(page)
    for title in ("Tubing Pressure", "Peak Rod Load", "Battery"):
        switch(page, title)
    page.click("#btn-play")
    assert page.inner_text("#mode") == "REPLAY"
    live(page)
    page.wait_for_selector(".now-live")
    assert page.inner_text("#now-mode") == "LIVE NOW"
    assert not page.is_visible("#btn-play") and not page.is_visible("#mode") and not page.is_visible("#chart")  # Replay is off and out of sight
    page.wait_for_function(f"{CHART}.series.length === 3")

    names = page.evaluate(f"{CHART}.series.map((s) => s.id)")
    paces = {name: {b[0] - a[0] for a, b in zip(points(page, name), points(page, name)[1:])} for name in names}
    assert paces["TP"] == {5000} and paces["VB"] == {30000} and {2000} in paces.values()

    before = points(page, "TP")[-1][0]
    page.wait_for_function(f"(was) => {CHART}.series.find((s) => s.id === 'TP').data.at(-1)[0] > was", arg=before, timeout=15000)
    assert abs(time.time() * 1000 - points(page, "TP")[-1][0]) < 10_000  # the worker's own clock, not the history file's

    page.click('button[aria-label="Draw Casing Pressure"]')
    page.wait_for_function(f"{CHART}.series.length === 4")
    assert len(points(page, "CP")) > 5  # it was already being read, so its past minutes are there at once

    page.click('#time-mode button:text-is("History")')
    page.wait_for_selector("#chart canvas")
    assert page.inner_text("#mode") == "HISTORICAL"


def test_hold_late_and_recover(sites, visit, worker):
    page = visit(sites["today"])
    calc_off(page)
    switch(page, "Tubing Pressure")
    live(page)
    page.wait_for_selector(".now-live")
    page.click("#now-hold")
    page.wait_for_function("document.querySelector('#now-mode').textContent === 'HELD'")
    edge = page.evaluate(f"{CHART}.xAxis[0].max")
    page.wait_for_timeout(2500)
    assert page.evaluate(f"{CHART}.xAxis[0].max") == edge
    page.click('#now-hold:text-is("Catch up")')
    page.wait_for_function(f"(was) => {CHART}.xAxis[0].max > was", arg=edge)

    worker.paused.set()
    page.wait_for_function("document.querySelector('#now-mode').textContent === 'LATE'", timeout=25000)
    worker.paused.clear()
    page.wait_for_selector(".now-live", timeout=15000)


def test_a_formula_is_not_shown_as_live_and_finance_has_no_live_now(sites, visit, worker):
    page = visit(sites["today"])
    calc_off(page)
    page.click('button[aria-label="Put a formula on Tubing Pressure"]')
    page.click('[data-fx="001"]') if page.locator('[data-fx="001"]').count() else page.locator("[data-fx]").first.click()
    page.wait_for_selector(".applied")
    live(page)
    page.wait_for_selector(".now-live")
    page.wait_for_function("document.querySelector('.applied .value').textContent === 'history'")
    assert "not drawn here yet" in page.inner_text("#now-note")
    page.click('#mode-switch button:text-is("Finance")')
    page.wait_for_selector("#time-mode", state="hidden")
    assert not page.is_visible("#now")

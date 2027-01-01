"""Finance streams on made-up prices. No test here touches the network or the real market_data/ folder."""
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import app as server
import fetch_prices as fp
from calc import market
from calc.data import WellData
from calc.engine import evaluate, plain
from calc.market import MarketData
from calc.templates import catalog

NOW = pd.Timestamp("2026-12-31 23:00", tz="UTC")


def yahoo(days, seed=1, split=None, dividend=None, skip=(), hourly=False, hourly_split_missing=False, price=100.0):
    """A table like yfinance's with auto_adjust off: split-adjusted close, and Adj Close with dividends on daily bars only."""
    days = pd.bdate_range(days[0], days[1], tz=fp.ZONE)
    days = days[~days.strftime("%Y-%m-%d").isin(list(skip))]
    close = price * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, .01, len(days))))
    if hourly:
        at = pd.DatetimeIndex([d + pd.Timedelta(hours=9 + h, minutes=30) for d in days for h in range(7)])
        shape = np.tile(np.linspace(.997, 1, 7), len(days))
        close = np.repeat(close, 7) * shape
        if hourly_split_missing:
            close = np.where(at < pd.Timestamp(split, tz=fp.ZONE), close * 10, close)
        return pd.DataFrame({"Open": close, "High": close * 1.001, "Low": close * .999, "Close": close, "Volume": 1}, index=at)
    adj = close * np.where(days < pd.Timestamp(dividend, tz=fp.ZONE), .98, 1.0) if dividend else close
    return pd.DataFrame({"Open": close, "High": close * 1.001, "Low": close * .999, "Close": close, "Adj Close": adj, "Volume": 1}, index=days)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(market, "FOLDER", tmp_path / "market_data")
    (tmp_path / "market_data").mkdir()
    return tmp_path / "market_data"


def save(folder, skip=("2026-08-12",)):
    """Six stocks. TSLA has one day missing that the others traded."""
    for i, t in enumerate(market.TICKERS):
        gone = skip if t == "TSLA" else ()
        daily = yahoo(("2016-01-04", "2026-12-30"), seed=i, skip=gone, price=100 * (i + 1))
        at = daily.index[daily.index >= pd.Timestamp("2025-01-02", tz=fp.ZONE)]
        bars = pd.DatetimeIndex([d + pd.Timedelta(hours=9 + h, minutes=30) for d in at for h in range(7)])
        close = np.repeat(daily.loc[at, "Close"].to_numpy(), 7) * np.tile(np.linspace(.997, 1, 7), len(at))
        hourly = pd.DataFrame({"Open": close, "High": close * 1.001, "Low": close * .999, "Close": close}, index=bars)
        fp.update(t, lambda _, interval: daily if interval == "1d" else hourly, folder, NOW)


@pytest.fixture
def api(folder, tmp_path, monkeypatch):
    monkeypatch.setattr(server, "USERDATA", tmp_path / "user")
    client = TestClient(server.app)
    client.params = {"companyId": "000"}
    token = client.post("/zdapi/auth/login", params={"username": server.USER, "password": server.PASS}).json()["token"]
    client.headers["Authorization"] = f"Bearer {token}"
    return client


# ---------------------------------------------------------------- fetching

def test_a_split_or_dividend_never_looks_like_a_crash(folder):
    args = dict(seed=3, split="2026-06-10")
    daily = yahoo(("2026-01-02", "2026-12-30"), **args, dividend="2026-09-01")
    hourly = yahoo(("2026-01-02", "2026-12-30"), **args, hourly=True, hourly_split_missing=True)
    lines = fp.update("NVDA", lambda _, interval: daily if interval == "1d" else hourly, folder, NOW)
    for name in ("daily", "hourly"):
        move = fp.saved(folder / f"NVDA_{name}.csv")["close"].pct_change().abs().max()
        assert move < .06, (name, move)
    assert any("split missing" in x for x in lines)
    days, hours = (fp.saved(folder / f"NVDA_{n}.csv")["close"] for n in ("daily", "hourly"))
    last = hours.groupby(hours.index.str[:10]).last()
    assert np.allclose(last, days.reindex(last.index), rtol=1e-4)  # the same dividend adjustment on both


def test_a_rerun_adds_new_bars_keeps_old_ones_and_rescales_them(folder):
    full = yahoo(("2024-01-02", "2026-12-30"), seed=5)
    hours = yahoo(("2024-01-02", "2026-12-30"), seed=5, hourly=True)
    cut = pd.Timestamp("2026-06-30", tz=fp.ZONE)
    first = lambda _, i: full[full.index <= cut] if i == "1d" else hours[hours.index <= cut + pd.Timedelta("1D")]
    fp.update("XOM", first, folder, NOW)
    before = {n: fp.saved(folder / f"XOM_{n}.csv") for n in ("daily", "hourly")}
    # Then a 4-for-1 split: Yahoo now shows every price a quarter as high, and hourly bars only from 2025 on.
    quarter = lambda f: f.assign(**{c: f[c] / 4 for c in f.columns if c != "Volume"})
    late = pd.Timestamp("2025-01-01", tz=fp.ZONE)
    lines = fp.update("XOM", lambda _, i: quarter(full) if i == "1d" else quarter(hours[hours.index >= late]), folder, NOW)
    after = {n: fp.saved(folder / f"XOM_{n}.csv") for n in ("daily", "hourly")}
    for n in after:
        assert set(before[n].index) <= set(after[n].index) and len(after[n]) > len(before[n])
        assert after[n]["close"].pct_change().abs().max() < .06
        assert after[n].index.is_monotonic_increasing and after[n].index.is_unique
    assert after["hourly"].index[0].startswith("2024-01-02") and any("rescaled by 0.2500" in x for x in lines)


def test_a_failed_download_leaves_the_saved_file_alone(folder):
    save(folder)
    before = (folder / "SPY_daily.csv").read_bytes()
    with pytest.raises(ValueError, match="nothing back"):
        fp.update("SPY", lambda _, i: yahoo(("2026-01-02", "2026-12-30")) if i == "1d" else pd.DataFrame(), folder, NOW)
    assert (folder / "SPY_daily.csv").read_bytes() == before and not list(folder.glob("*.part"))


def test_a_bar_still_trading_waits_for_the_next_run(folder):
    noon = pd.Timestamp("2026-12-30 12:05", tz=fp.ZONE)
    fp.update("SPY", lambda _, i: yahoo(("2026-12-01", "2026-12-30"), hourly=i == "1h"), folder, noon.tz_convert("UTC"))
    assert fp.saved(folder / "SPY_daily.csv").index[-1] == "2026-12-29"
    assert fp.saved(folder / "SPY_hourly.csv").index[-1] == "2026-12-30 10:30"


def test_the_three_dates_are_printed(folder):
    save(folder)
    lines = fp.checks(folder)
    assert len(lines) == 3 and all(day in line and "%" in line for line, (day, _) in zip(lines, fp.CHECKS))


def test_prices_never_reach_git():
    rules = (server.ROOT / ".gitignore").read_text().splitlines()
    assert "market_data/" in rules


# ---------------------------------------------------------------- bars in consecutive slots

def test_closed_hours_are_gone_and_a_missing_day_is_a_gap_for_that_stock_only(folder):
    save(folder)
    data = MarketData("hourly")
    at = [i for i, b in enumerate(data.bars) if b.startswith("2026-08-12")]
    assert len(at) == 7 and list(data.bars) == sorted(set(data.bars))
    assert all(v is None for v in plain(data.alias("TSLA"))[at[0]:at[-1] + 1])
    assert all(v is not None for v in plain(data.alias("NVDA")))
    weekend = pd.to_datetime([b[:10] for b in data.bars]).dayofweek
    assert weekend.max() <= 4


@pytest.mark.parametrize("interval", ["hourly", "daily"])
def test_every_one_stream_formula_runs_and_none_is_blank(folder, interval):
    save(folder)
    data = MarketData(interval)
    blank = []
    for t in catalog():
        if not t["one_stream"]:
            continue
        code = t["code"].replace("X = TP", "X = NVDA", 1)
        out, = evaluate(data.field, code, interval, data=MarketData(interval)).outputs.values()
        if all(v is None for v in plain(out)):
            blank.append(t["id"])
    assert blank in ([], ["167", "168"])  # two-limit rules with pressure limits that a price may never cross


def test_a_formula_gives_the_same_numbers_on_a_well_and_on_prices(folder, monkeypatch):
    """The same readings through both data classes must give the same answers."""
    save(folder)
    prices = MarketData("hourly")
    x = prices.alias("NVDA").data
    times = pd.date_range("2026-01-01", periods=len(x), freq="15min")
    frame = pd.DataFrame({"F7": x}, index=times)
    from calc.data import Field
    field = Field([{"id": i, "typeCode": t} for i, t in ((20001, "POC"), (10001, "MTR"), (30001, "CMP"))],
                  {"POC": {"fields": [{"id": "F7", "dataType": "NUMBER", "title": "Tubing Pressure", "unit": "PSIG"}]}}, lambda d: frame if d["id"] == 20001 else None)
    for fid in ("B01", "B02", "B31", "B33", "134"):
        code = next(t for t in catalog() if t["id"] == fid)["code"]
        a, = evaluate(field, code, 1, data=WellData(field, 1)).outputs.values()
        b, = evaluate(prices.field, code.replace("X = TP", "X = NVDA", 1), "hourly", data=MarketData("hourly")).outputs.values()
        assert plain(a) == plain(b), fid


# ---------------------------------------------------------------- routes

def test_with_nothing_saved_the_routes_say_what_to_run(api):
    got = api.get("/sandbox/market").json()
    assert got["saved"] is False and got["count"] == 0 and "fetch_prices.py" in got["commands"][1]
    assert [t["names"][0] for t in got["tags"]] == ["NVDA", "MSFT", "AMZN", "TSLA", "XOM", "SPY"]
    assert api.get("/sandbox/market/series", params={"tags": "NVDA"}).status_code == 400
    run = api.post("/sandbox/calculations/preview", json={"source": 'output("x", NVDA)', "params": {}, "market": "daily"}).json()
    assert run["ok"] is False and "fetch_prices.py" in run["errors"][0]["hint"]


def test_routes_share_one_timeline_and_apply_works(api, folder):
    save(folder)
    for interval in ("hourly", "daily"):
        ref = api.get("/sandbox/market", params={"interval": interval}).json()
        got = api.get("/sandbox/market/series", params={"interval": interval, "tags": "NVDA,SPY"}).json()
        run = api.post("/sandbox/formulas/B33/apply", json={"stream": "NVDA", "market": interval}).json()
        assert run["ok"] and run["well"] == interval and "X = NVDA" in run["code"]
        for part in (got, run):
            assert (part["start"], part["step"], part["count"]) == (ref["start"], ref["step"], ref["count"])
        assert len(ref["bars"]) == ref["count"] == len(got["series"]["SPY"]["values"])
    assert api.post("/sandbox/formulas/B33/apply", json={"stream": "TP", "market": "daily"}).json()["ok"] is False
    assert api.post("/sandbox/formulas/B33/apply", json={"stream": "NVDA", "well": 1}).json()["ok"] is False
    assert api.post("/sandbox/calculations/fleet", json={"source": 'output("x", NVDA)', "params": {}, "market": "daily"}).status_code == 422
    assert api.get("/sandbox/market", params={"interval": "weekly"}).status_code == 422


def test_time_results_are_given_in_bars(api, folder):
    save(folder)
    code = 'output("slope", rate_of_change(NVDA, "1h"))\noutput("plain", delta(NVDA, "1h"))\noutput("since", elapsed_since(NVDA > 0))\noutput("age", age(NVDA))'
    run = api.post("/sandbox/calculations/preview", json={"source": code, "params": {}, "market": "daily"}).json()
    slope, change, since, age = run["outputs"]
    assert slope["unit"] == "USD/bar" and since["unit"] == age["unit"] == "bars"
    assert slope["values"][-1] == pytest.approx(change["values"][-1] / 4, abs=1e-5)


def test_new_prices_show_without_a_restart(api, folder):
    save(folder)
    before = api.get("/sandbox/market", params={"interval": "daily"}).json()["count"]
    with (folder / "NVDA_daily.csv").open("a") as f:
        f.write("2026-12-31,1,1,1,100\n")
    assert api.get("/sandbox/market", params={"interval": "daily"}).json()["count"] == before + 1


def test_a_finance_calculation_can_be_saved(api, folder):
    save(folder)
    got = api.post("/sandbox/calculations", json={"name": "Spread", "source": 'output("x", NVDA - SPY)', "params": {}}).json()
    assert got["valid"]

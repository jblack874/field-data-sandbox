r"""Save hourly and daily prices for the Finance side of the Workbench. Run it again any time to add new bars.

    .\.venv\Scripts\python.exe -m pip install yfinance==1.9.0
    .\.venv\Scripts\python.exe fetch_prices.py

Prices come from Yahoo through yfinance, for personal use. They stay in market_data/ on this computer, which git ignores.

Everything is adjusted for splits and dividends. Yahoo adjusts daily bars for dividends but not hourly ones, so the hourly
bars borrow each day's adjustment from the daily file. A later split or dividend moves every older price, so bars kept
from an earlier run are rescaled to match the new ones. Without that, the join would look like a crash.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import pandas as pd

ZONE, PRICES = "America/New_York", ["open", "high", "low", "close"]
FIRST_DAY = "2016-01-01"
CHECKS = [("2023-05-25", "about +24%"), ("2024-06-10", "small: the 10-for-1 split must not show"), ("2025-01-27", "about -17%")]


def tidy(frame: pd.DataFrame, hourly: bool) -> pd.DataFrame:
    """Yahoo's table as open, high, low, close and adj, by New York bar time."""
    if frame is None or frame.empty:
        raise ValueError("Yahoo sent nothing back")
    out = frame.rename(columns=str.lower).rename(columns={"adj close": "adj"})
    if "adj" not in out:
        out["adj"] = out["close"]
    out = out[[*PRICES, "adj"]].astype(float)
    at = out.index
    at = at.tz_localize(ZONE) if at.tz is None else at.tz_convert(ZONE)
    if hourly:
        regular = (at.minute == 30) & (at.hour >= 9) & (at.hour <= 15)  # Yahoo sometimes adds a stray bar at the close
        out, at = out[regular], at[regular]
    out.index = at.strftime("%Y-%m-%d %H:%M" if hourly else "%Y-%m-%d")
    out.index.name = "bar"
    out = out[(out[PRICES] > 0).all(axis=1) & (out["adj"] > 0)]
    return out[~out.index.duplicated(keep="last")].sort_index()


def finished(frame: pd.DataFrame, hourly: bool, now: pd.Timestamp) -> pd.DataFrame:
    """Leave out a bar that is still trading. The next run picks it up."""
    now = now.tz_convert(ZONE)
    last = (now - pd.Timedelta("1h")).strftime("%Y-%m-%d %H:%M") if hourly else (now if now.hour >= 17 else now - pd.Timedelta("1D")).strftime("%Y-%m-%d")
    return frame[frame.index <= last]


def adjust_daily(daily: pd.DataFrame) -> pd.DataFrame:
    return daily[PRICES].mul(daily["adj"] / daily["close"], axis=0)


def adjust_hourly(hourly: pd.DataFrame, daily: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Give every hourly bar its day's dividend adjustment, and undo a split Yahoo has not applied to hourly bars yet."""
    day = pd.Series(hourly.index.str[:10], index=hourly.index)
    factor = day.map(daily["adj"] / daily["close"])
    last = hourly["close"].groupby(day).last()
    split = (daily["close"].reindex(last.index) / last).dropna()
    split = split[(split > 1.25) | (split < 0.8)]  # a day's last hour ends at the close, so only a missed split is this far off
    factor = factor.mul(day.map(split).fillna(1.0))
    return hourly[PRICES].mul(factor.bfill().ffill(), axis=0), list(split.index)


def merge(old: pd.DataFrame | None, new: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    """New bars win. Bars only the old file has are kept, rescaled by what changed at the nearest bar both files have."""
    if old is None or old.empty:
        return new, 1.0
    only = old.index.difference(new.index)
    both = old.index.intersection(new.index)
    if only.empty:
        return new, 1.0
    if both.empty:
        raise ValueError("The saved bars and the new ones do not overlap, so they cannot be joined safely. Move the old file away and run this again")
    ratio = (new.loc[both, "close"] / old.loc[both, "close"]).reindex(old.index).bfill().ffill()
    kept = old.loc[only, PRICES].mul(ratio.loc[only], axis=0)
    return pd.concat([kept, new]).sort_index(), float(ratio.iloc[0])


def saved(path: Path) -> pd.DataFrame | None:
    return pd.read_csv(path, index_col="bar", dtype={"bar": str}) if path.exists() else None


def write(path: Path, frame: pd.DataFrame) -> None:
    """Swap the whole file in at once, so a stop half way never leaves a broken one."""
    part = path.with_suffix(".part")
    frame[PRICES].round(6).to_csv(part, index_label="bar", lineterminator="\n")
    os.replace(part, path)


def update(ticker: str, get, folder: Path, now: pd.Timestamp) -> list[str]:
    """get(ticker, interval) returns Yahoo's unadjusted table. Nothing is written unless both tables arrive whole."""
    daily = finished(tidy(get(ticker, "1d"), False), False, now)
    hourly = finished(tidy(get(ticker, "1h"), True), True, now)
    hours, splits = adjust_hourly(hourly, daily)
    lines, ready = [], []
    for name, new in (("daily", adjust_daily(daily)), ("hourly", hours)):
        path = folder / f"{ticker}_{name}.csv"
        old = saved(path)
        joined, ratio = merge(old, new)
        ready.append((path, joined))
        added = len(joined) - (0 if old is None else len(old))
        lines.append(f"  {ticker:<5}{name:<7}{len(joined):>6,} bars, {added:,} new, {joined.index[0]} to {joined.index[-1]}" + (f", older bars rescaled by {ratio:.4f}" if abs(ratio - 1) > 1e-4 else ""))
    if splits:
        lines.append(f"  {ticker:<5}hourly bars on {len(splits)} days had a split missing. Fixed from the daily prices")
    for path, frame in ready:
        write(path, frame)
    return lines


def from_yahoo(ticker: str, interval: str) -> pd.DataFrame:
    import yfinance as yf
    # For hourly bars yfinance turns "max" into the last 730 days, which is as far back as Yahoo goes.
    span = {"period": "max"} if interval == "1h" else {"start": FIRST_DAY}
    return yf.Ticker(ticker).history(interval=interval, auto_adjust=False, actions=False, prepost=False, **span)


def checks(folder: Path) -> list[str]:
    frame = saved(folder / "NVDA_daily.csv")
    if frame is None:
        return []
    move = frame["close"].pct_change() * 100
    return [f"  {day}   {move[day]:+6.1f}%   expect {text}" if day in move.index else f"  {day}   not in the file" for day, text in CHECKS]


def main() -> int:
    from calc.market import FOLDER, TICKERS
    ap = argparse.ArgumentParser(description="Save hourly and daily prices for the Finance streams.")
    ap.add_argument("tickers", nargs="*", help=f"Only these. All of them if left out: {' '.join(TICKERS)}")
    chosen = [t.upper() for t in ap.parse_args().tickers] or list(TICKERS)
    if unknown := [t for t in chosen if t not in TICKERS]:
        print(f"Not one of the Finance streams: {', '.join(unknown)}")
        return 1
    try:
        import yfinance  # noqa: F401
    except ImportError:
        print(r"yfinance is not installed. Run:  .\.venv\Scripts\python.exe -m pip install yfinance==1.9.0")
        return 1
    FOLDER.mkdir(exist_ok=True)
    failed = []
    print(f"Saving to {FOLDER}")
    for ticker in chosen:
        try:
            print("\n".join(update(ticker, from_yahoo, FOLDER, pd.Timestamp.now(tz="UTC"))), flush=True)
        except Exception as error:  # one bad ticker must not stop the rest, and its saved file is untouched
            failed.append(ticker)
            print(f"  {ticker:<5}failed: {str(error).rstrip(". ")}. Its saved bars are unchanged", flush=True)
    if lines := checks(FOLDER):
        print("\nNVDA, change from the day before:\n" + "\n".join(lines))
    print(f"\n{'Try again later for ' + ', '.join(failed) if failed else 'Done. Open the Workbench and pick Finance at the top of the streams list'}.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

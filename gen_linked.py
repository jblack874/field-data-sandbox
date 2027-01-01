"""Generate the optional, openly specified 90-day history for partial derivatives."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from gen_data import (ALL_DEVICES, COLS, COMPRESSORS, END, START, family, noise,
                      previous_contract_day_average, simulate, text)

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config" / "linked_wells.json"
GRID = pd.date_range(START, END, freq="15min", inclusive="left")
DAYS = np.arange(len(GRID)) / 96


def coefficients(config, spec, first, second):
    """The public slopes are central values. Drift the pair a quarter cycle apart."""
    phase = 2 * np.pi * (DAYS + spec["phase_days"]) / config["drift_days"]
    drift = config["drift_fraction"]
    return (spec[first] * (1 + drift * np.sin(phase)),
            spec[second] * (1 + drift * np.cos(phase)))


def response(rng, baseline, x, z, slopes, share):
    """Set the independent innovation scale using the variance of the drivers' hourly moves."""
    if not 0 < share < 1:
        raise ValueError("Each explained share must be strictly between zero and one.")
    bx, bz = slopes
    signal = bx * (x - x.mean()) + bz * (z - z.mean())
    # Var(e[t] - e[t-4]) = 2 * sigma**2 * (1 - rho**4) for stationary AR(1) noise.
    rho = .25
    sigma = np.std(signal[4:] - signal[:-4]) * np.sqrt((1 - share) / (share * 2 * (1 - rho**4)))
    return baseline + signal + noise(rng, len(signal), rho, sigma)


def readings(config):
    """Reuse the clean in-memory field model only. No training set or hidden labels are loaded."""
    rng = np.random.default_rng(config["seed"])
    source = simulate(rng, GRID)
    fault = config["fault"]
    start = GRID.get_loc(pd.Timestamp(fault["start"]))
    length = 4 * fault["hours"]
    if fault["well"] not in range(1, 26) or length != 48 or start + length > len(GRID):
        raise ValueError("Choose one well and a complete 12-hour interval in the history.")
    for spec in config["wells"]:
        w = spec["well"]
        meter, rod = source[10000 + w], source[20000 + w]
        cp, dp = rod["cas"], meter["dp"]
        if spec["slug_hours"]:
            # A pressure build and a delayed release. The cycle wanders slightly over time.
            angle = 2 * np.pi * DAYS * 24 / spec["slug_hours"] + .5 * np.sin(2 * np.pi * DAYS / 3)
            cp = cp + 13 * np.sin(angle)
            dp = dp * (1 + .06 * np.cos(angle)) ** 2
        q = meter["C"] * np.sqrt(dp * meter["sp"])
        tp = response(rng, rod["tub"].mean(), cp, q,
                      coefficients(config, spec, "tp_per_cp", "tp_per_q"), spec["tp_share"])
        amps = response(rng, rod["amps"].mean(), rod["peak"], rod["spm"],
                        coefficients(config, spec, "amps_per_peak", "amps_per_spm"), spec["amps_share"])
        if w == fault["well"]:
            tp[start:start + length] += fault["tp_offset_psi"]
        yield 10000 + w, dict(F1=dp, F2=meter["sp"], F3=meter["temp"], F4=q,
                              F5=previous_contract_day_average(q, GRID, meter["rate0"]), F6=meter["volts"],
                              S1="FLOWING", B1=np.where(meter["volts"] < 12.2, "true", "false"))
        yield 20000 + w, dict(F1=rod["spm"], F2=rod["run"].clip(0, 100), F3=rod["peak"],
                              F4=rod["low"], F5=rod["fill"].clip(0, 100), F6=amps, F7=tp, F8=cp,
                              S1="PUMPING", S2="AUTO", B1="false")

    # Keep the three shared compressors. The Workbench RATIO uses absolute pressures.
    day_wave = np.sin(2 * np.pi * (DAYS - 9 / 24))
    for spec in config["compressors"]:
        dev = spec["device"]
        unit = source[dev]
        ratio = (unit["disch"] + 14.7) / (unit["suct"] + 14.7)
        dt = response(rng, unit["dtemp"].mean(), ratio, day_wave,
                      coefficients(config, spec, "dt_per_ratio", "dt_per_day_wave"), spec["dt_share"])
        yield dev, dict(F1=unit["suct"], F2=unit["disch"], F3=dt, F4=unit["rpm"], F5=unit["oilp"],
                        F6=unit["oilt"], F7=unit["cool"], F8=unit["vib"], S1="RUNNING", S2="NONE", B1="false")


def generate(root=ROOT, *, replace=False):
    dest = root / "data_linked"
    if dest.resolve() != root.resolve() / dest.name:
        raise ValueError("Use a real data_linked directory, not a link or junction.")
    if dest.exists() and any(dest.iterdir()) and not replace:
        raise FileExistsError("data_linked already exists. Use --replace to regenerate its device CSVs.")
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    if sorted(w["well"] for w in config["wells"]) != list(range(1, 26)) or sorted(
            c["device"] for c in config["compressors"]) != COMPRESSORS:
        raise ValueError("The config must define each of the 25 wells and three compressors once.")
    stamps = GRID.strftime("%Y-%m-%d %H:%M:%S")
    with TemporaryDirectory(dir=root, prefix=".linked-") as temp:
        for dev, fields in readings(config):
            out = {"dateTime": stamps}
            for col in COLS[family(dev)]:
                value = fields[col]
                out[col] = text(value) if col.startswith("F") else value
            pd.DataFrame(out).to_csv(Path(temp) / f"{dev}.csv", index=False, lineterminator="\n")
        dest.mkdir(exist_ok=True)
        for dev in ALL_DEVICES:
            (Path(temp) / f"{dev}.csv").replace(dest / f"{dev}.csv")
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replace", action="store_true", help="Replace just the device CSVs in data_linked.")
    try:
        folder = generate(replace=parser.parse_args().replace)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    print(f"Wrote {len(ALL_DEVICES)} linked devices with {len(GRID)} quarter hours each to {folder}")

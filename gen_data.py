"""Create synthetic oil and gas SCADA history plus a hidden answer key.

Usage:  python gen_data.py [--seed N]
Writes data/<deviceId>.csv, answer_key/key.csv and answer_key/seed.txt.
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

METERS = list(range(10001, 10026))
RODLIFTS = list(range(20001, 20026))
COMPRESSORS = [30001, 30002, 30003]
ALL_DEVICES = METERS + RODLIFTS + COMPRESSORS
F6 = ["F1", "F2", "F3", "F4", "F5", "F6"]
COLS = {1: F6 + ["S1", "B1"],
        2: F6 + ["F7", "F8", "S1", "S2", "B1"],
        3: F6 + ["F7", "F8", "S1", "S2", "B1"]}

# type code: (device family, develops slowly, min steps, max steps); one step is 15 minutes
FAULTS = {
    "GAS_INTERFERENCE": (2, False, 16, 192), "PUMP_WEAR": (2, True, 384, 1344),
    "TUBING_LEAK": (2, True, 96, 672), "PARTED_RODS": (2, False, 24, 192),
    "MOTOR_OVERLOAD": (2, False, 16, 128), "STUCK_VALVE": (1, False, 16, 192),
    "METER_FREEZE": (1, True, 24, 160), "LIQUID_LOADING": (1, True, 96, 672),
    "BEARING_WEAR": (3, True, 288, 1152), "OIL_PRESSURE_LOSS": (3, True, 24, 192),
    "COOLING_FAULT": (3, True, 48, 384), "COMPRESSOR_TRIP": (3, False, 8, 96)}
CONTRACT_HOUR = 9
START, END = pd.Timestamp("2026-06-01"), pd.Timestamp("2026-08-30")
TEST_START = pd.Timestamp("2026-06-22")


def family(dev):
    return dev // 10000


def compressor_for(well):
    return 30001 if well <= 8 else 30002 if well <= 17 else 30003


def noise(rng, n, rho, sigma):
    """Autocorrelated noise with standard deviation sigma."""
    eps = rng.normal(0.0, sigma, n) * np.sqrt(1 - rho * rho)
    out = np.empty(n)
    out[0] = rng.normal(0.0, sigma)
    for i in range(1, n):
        out[i] = rho * out[i - 1] + eps[i]
    return out


def previous_contract_day_average(rate, base, first):
    """Average rate of the previous 09:00-to-09:00 day, held until the next rollover."""
    days = (base - pd.Timedelta(hours=CONTRACT_HOUR)).floor("D")
    means = pd.Series(rate).groupby(np.asarray(days)).mean().shift(1)
    out = pd.Series(np.asarray(days)).map(means).to_numpy(float)
    return np.where(np.isnan(out), first, out)


def runs(mask):
    edges = np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0]))
    return list(zip(edges[::2], edges[1::2]))


def text(values):
    out = []
    for v in values:
        s = "" if np.isnan(v) else f"{v:.3f}".rstrip("0").rstrip(".")
        out.append("0" if s == "-0" else s)
    return out


def simulate(rng, base):
    n = len(base)
    days = np.arange(n) / 96.0
    warm = np.sin(2 * np.pi * (base.hour + base.minute / 60 - 9).to_numpy() / 24)
    d = {}
    for w in range(1, 26):
        dp, sp, tf, rate = rng.normal([45, 145, 75, 310], [4, 10, 3, 35])
        decline = 1 - rng.uniform(.10, .30) * days / 90
        d[10000 + w] = {
            "dp": np.maximum(dp * decline ** 2 + noise(rng, n, .92, 1.2), 1),
            "sp": np.maximum(sp + noise(rng, n, .95, 2), 20),
            "temp": tf + 6.5 * warm + noise(rng, n, .94, 1),
            "volts": 12.7 + rng.normal(0, .12) + .1 * warm - .15 * days / 90 + noise(rng, n, .98, .03),
            "C": rate / np.sqrt(dp * sp), "rate0": rate, "line": np.zeros(n),
            "mult": np.ones(n), "tap": np.ones(n), "hold": np.zeros(n, bool)}
        spm, run, peak, low, fill, amps, tub, cas = rng.normal(
            [7.5, 84, 24500, 9800, 86, 38, 185, 95], [.7, 4, 1800, 900, 3.5, 3.5, 12, 8])
        d[20000 + w] = {
            "spm": spm + noise(rng, n, .9, .1), "run": run + noise(rng, n, .92, 1.5),
            "peak": peak + noise(rng, n, .9, 350), "low": low + noise(rng, n, .9, 220),
            "fill": min(fill, 93) + noise(rng, n, .93, 2), "fill0": min(fill, 93),
            "amps": amps + noise(rng, n, .88, 1), "peak0": peak,
            "tub": tub + noise(rng, n, .94, 3.5), "cas": cas + noise(rng, n, .94, 2.5),
            "alarm": np.zeros(n, bool), "idle": np.zeros(n, bool), "hand": np.zeros(n, bool)}
    for c in COMPRESSORS:
        s, p, t, rpm, op, ot, ct, vib = rng.normal(
            [62, 940, 265, 1180, 58, 178, 182, .35], [3, 25, 8, 25, 2.5, 5, 5, .04])
        disch = p + noise(rng, n, .93, 10)
        oil = ot + 8 * warm + noise(rng, n, .95, 1.8)
        d[c] = {"suct": s + noise(rng, n, .93, 1.2), "disch": disch, "disch0": p,
                "dtemp": t + 7 * warm + noise(rng, n, .92, 3),
                "rpm": rpm + noise(rng, n, .88, 12), "oilp": op + noise(rng, n, .92, 1),
                "oilt": oil, "oilt0": ot, "cool": ct + 9 * warm + noise(rng, n, .95, 2),
                "vib": vib + noise(rng, n, .9, .02), "code": np.full(n, "NONE", dtype=object),
                "esd": np.zeros(n, bool)}
    for v in d.values():
        v["down"] = np.zeros(n, bool)
    return d


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=int)
    seed = ap.parse_args().seed
    if seed is None:
        seed = int(np.random.SeedSequence().entropy % (2 ** 31 - 1))
    data, key_dir = Path("data"), Path("answer_key")
    data.mkdir(exist_ok=True)
    key_dir.mkdir(exist_ok=True)
    for old in data.glob("*.csv"):
        old.unlink()
    (key_dir / "seed.txt").write_text(f"{seed}\n", encoding="utf-8")

    rng = np.random.default_rng(seed)
    base = pd.date_range(START, END, freq="15min", inclusive="left")
    n = len(base)
    test0 = int((TEST_START - START) / pd.Timedelta(minutes=15))
    d = simulate(rng, base)
    key, sensor = [], []

    def record(dev, kind, code, a, b, sev, fields, cause=""):
        eid = f"EVT{len(key) + 1:04d}"
        key.append([eid, dev, kind, code, str(base[a]), str(base[b - 1]), sev, fields, cause])
        return eid

    # ---- faults: every type at least twice, at least 40 inside the test window
    clean = set(rng.choice(np.arange(1, 26), 7, replace=False).tolist())
    total = int(rng.integers(48, 59))
    codes = list(FAULTS) * 2
    codes += list(rng.choice(list(FAULTS), total - len(codes)))
    rng.shuffle(codes)
    early = int(rng.integers(3, total - 41))
    placed = []
    for i, code in enumerate(codes):
        fam, slow, lo, hi = FAULTS[code]
        for _ in range(200):
            dev = int(rng.choice(COMPRESSORS)) if fam == 3 else \
                fam * 10000 + int(rng.choice([w for w in range(1, 26) if w not in clean]))
            size = int(rng.integers(lo, hi + 1))
            a = int(rng.integers(24, test0 - 24)) if i < early else int(rng.integers(test0, n - size - 24))
            b = min(a + size, n - 24)
            if not any(p[0] == dev and p[1] == code and a < p[3] + 96 and p[2] < b + 96 for p in placed):
                break
        placed.append((dev, code, a, b))
        sev, v, s = int(rng.integers(1, 6)), d[dev], slice(a, b)
        ramp = np.linspace(.1, 1, b - a) if slow else np.ones(b - a)
        mag = (.25 + .75 * sev / 5) * ramp
        down = None
        if code == "GAS_INTERFERENCE":
            v["fill"][s] -= 32 * mag * rng.uniform(.6, 1.2, b - a)
            fields = "F4;F5;F6"
        elif code == "PUMP_WEAR":
            v["fill"][s] -= 22 * mag
            v["run"][s] += 10 * mag
            fields = "F2;F4;F5;F6"
        elif code == "TUBING_LEAK":
            v["tub"][s] -= 45 * mag
            v["peak"][s] -= 2200 * mag
            v["run"][s] += 8 * mag
            fields = "F2;F3;F7"
        elif code == "PARTED_RODS":
            v["peak"][s] *= 1 - .6 * mag
            v["low"][s] *= 1 - .3 * mag
            v["amps"][s] *= 1 - .4 * mag
            v["alarm"][s] = True
            fields = "F3;F4;F6;B1"
            if sev >= 4:
                down = (a + 8, b)
        elif code == "MOTOR_OVERLOAD":
            v["amps"][s] += 18 * mag
            v["alarm"][s] = sev >= 3
            fields = "F6;B1" if sev >= 3 else "F6"
        elif code == "STUCK_VALVE":
            v["mult"][s] *= 1 - .5 * mag
            fields = "F1;F4"
        elif code == "METER_FREEZE":
            v["tap"][s] *= 1 - .8 * mag
            v["hold"][s] = True
            fields = "F1;F4"
        elif code == "LIQUID_LOADING":
            v["mult"][s] *= np.clip(1 - .35 * mag + .12 * mag * noise(rng, b - a, .5, 1), .1, 1.2)
            fields = "F1;F4"
        elif code == "BEARING_WEAR":
            v["vib"][s] += .6 * mag
            v["oilt"][s] += 14 * mag
            fields = "F6;F8"
        elif code == "OIL_PRESSURE_LOSS":
            v["oilp"][s] -= 26 * mag
            fields = "F5"
            if sev >= 4:
                down = ((a + b) // 2, b)
                v["code"][slice(*down)] = "LOW_OIL_PRESSURE"
        elif code == "COOLING_FAULT":
            v["cool"][s] += 32 * mag
            v["oilt"][s] += 18 * mag
            v["dtemp"][s] += 20 * mag
            fields = "F3;F6;F7"
        else:
            down = (a, b)
            v["code"][s] = "ESD_TRIP"
            v["esd"][s] = True
            fields = "F2;F4;F5;F8;S1;S2;B1"
        if down and "S1" not in fields:
            fields += ";S1"
        eid = record(dev, "FAULT", code, a, b, sev, fields)
        if down:  # only equipment that actually stops affects its neighbours
            x, y = down
            v["down"][x:y] = True
            if fam == 2:
                late = min(n, y + int(rng.integers(12, 36)))
                d[dev - 10000]["mult"][x + 4:late] *= .6
                record(dev - 10000, "FAULT", code, x + 4, late, sev, "F1;F4", eid)
            else:
                for w in (w for w in range(1, 26) if compressor_for(w) == dev):
                    late = min(n, y + 8)
                    rise = np.minimum(np.arange(late - x) / 8, 1)
                    d[10000 + w]["line"][x:late] += 35 * rise
                    d[10000 + w]["mult"][x:late] *= 1 - .45 * rise
                    d[20000 + w]["cas"][x:late] += 22 * rise
                    d[20000 + w]["tub"][x:late] += 25 * rise
                    record(10000 + w, "FAULT", code, x, late, sev, "F1;F2;F4", eid)
                    record(20000 + w, "FAULT", code, x, late, sev, "F7;F8", eid)

    # ---- decoys: unusual but normal
    decoys = ["PLANNED_SHUTIN", "SETPOINT_CHANGE", "HOT_DAY"]
    decoys += list(rng.choice(decoys, int(rng.integers(7, 13))))
    hot_used = set()
    for code in decoys:
        if code == "PLANNED_SHUTIN":
            w, size = int(rng.integers(1, 26)), int(rng.integers(16, 64))
            a = int(rng.integers(24, n - size - 24))
            m, r = d[10000 + w], d[20000 + w]
            m["down"][a:a + size] = r["down"][a:a + size] = True
            r["idle"][a:a + size] = r["hand"][a:a + size] = True
            eid = record(10000 + w, "DECOY", code, a, a + size, 1, "F1;F4;S1")
            record(20000 + w, "DECOY", code, a, a + size, 1, "F1;F2;F3;F4;F5;F6;S1;S2", eid)
        elif code == "SETPOINT_CHANGE":
            size = int(rng.integers(192, 960))
            a = int(rng.integers(24, n - size - 24))
            if rng.random() < .5:
                dev = int(rng.choice(COMPRESSORS))
                d[dev]["disch"][a:a + size] += 45
                fields = "F2;F3"
            else:
                dev = int(rng.choice(RODLIFTS))
                step = float(rng.choice([-1.2, 1.2]))
                d[dev]["spm"][a:a + size] += step
                d[dev]["run"][a:a + size] -= 5 * step
                d[dev]["amps"][a:a + size] += 1.5 * step
                fields = "F1;F2;F6"
            record(dev, "DECOY", code, a, a + size, 1, fields)
        else:
            day = int(rng.choice([x for x in range(2, 88) if x not in hot_used]))
            hot_used |= {day - 1, day, day + 1}
            a, b = day * 96 + 40, day * 96 + 80
            bump = np.sin(np.linspace(0, np.pi, b - a))
            first = ""
            for dev in ALL_DEVICES:
                v = d[dev]
                if family(dev) == 1:
                    v["temp"][a:b] += 12 * bump
                    fields = "F3"
                elif family(dev) == 2:
                    v["amps"][a:b] += 1.5 * bump
                    fields = "F6"
                else:
                    for name, up in (("dtemp", 14), ("oilt", 12), ("cool", 13)):
                        v[name][a:b] += up * bump
                    fields = "F3;F6;F7"
                eid = record(dev, "DECOY", code, a, b, 1, fields, first)
                first = first or eid

    # ---- data problems: applied to the finished readings
    problems = ["FROZEN_VALUE", "DROPOUT", "SPIKE", "SENSOR_DRIFT"]
    for code in problems * 2 + list(rng.choice(problems, int(rng.integers(8, 17)))):
        dev = int(rng.choice(ALL_DEVICES))
        col = {1: "F2", 2: "F3", 3: "F2"}[family(dev)] if rng.random() < .5 else \
            {1: "F1", 2: "F7", 3: "F7"}[family(dev)]
        size = {"SPIKE": 1, "DROPOUT": int(rng.integers(4, 96)), "FROZEN_VALUE": int(rng.integers(12, 160)),
                "SENSOR_DRIFT": int(rng.integers(192, 960))}[code]
        a = int(rng.integers(24, n - size - 24))
        whole = code == "DROPOUT" and rng.random() < .5
        sev = int(rng.integers(1, 6))
        sensor.append((dev, code, a, a + size, sev, "ROW" if whole else col))
        moved = ";F4" if family(dev) == 1 else ""
        record(dev, "DATA_PROBLEM", code, a, a + size, sev,
               ";".join(c for c in COLS[family(dev)] if c[0] == "F") if whole else col + moved)

    # ---- turn the simulation into readings and write them
    rows = 0
    for dev in ALL_DEVICES:
        v, fam, down = d[dev], family(dev), d[dev]["down"]
        if fam == 1:
            sp = v["sp"] + v["line"]
            dp = v["dp"] * v["sp"] / sp * v["mult"] ** 2 * v["tap"]
            for a, b in runs(v["hold"]):  # plugged taps go quiet as well as low
                dp[a:b] = pd.Series(dp[a:b]).ewm(span=24).mean()
            f = {"F1": np.where(down, 0, dp), "F2": sp, "F3": v["temp"], "F6": np.clip(v["volts"], 10, 14.5)}
        elif fam == 2:
            fill = np.clip(v["fill"], 0, 100)
            f = {"F1": v["spm"], "F2": np.clip(v["run"], 0, 100), "F3": v["peak"],
                 "F4": v["low"] + np.maximum(v["fill0"] - fill, 0) * 110, "F5": fill,
                 "F6": v["amps"] - np.maximum(v["fill0"] - fill, 0) * .12 + .0008 * (v["peak"] - v["peak0"])}
            f = {k: np.where(down, 0, np.maximum(x, 0)) for k, x in f.items()}
            f |= {"F7": np.maximum(v["tub"], 0), "F8": np.maximum(v["cas"], 0)}
        else:
            dtemp = v["dtemp"] + .12 * (v["disch"] - v["disch0"])
            f = {"F1": v["suct"] + 20 * down, "F2": v["disch"].copy(), "F3": dtemp,
                 "F4": np.where(down, 0, v["rpm"]), "F6": v["oilt"].copy(), "F7": v["cool"].copy(),
                 "F5": np.where(down, 0, np.maximum(v["oilp"] - .08 * (v["oilt"] - v["oilt0"]), 0)),
                 "F8": np.where(down, .01, np.maximum(v["vib"], 0))}
            for a, b in runs(down):
                fade = np.exp(-np.arange(1, b - a + 1) / 12)
                for c, rest in (("F2", 90), ("F3", 90), ("F6", 90), ("F7", 90)):
                    f[c][a:b] = rest + (f[c][a - 1] - rest) * fade
        keep = np.ones(n, bool)
        blanks = []
        for _, code, a, b, sev, col in (x for x in sensor if x[0] == dev):
            if col == "ROW":
                keep[a:b] = False
            elif code == "DROPOUT":
                blanks.append((col, a, b))
            elif code == "FROZEN_VALUE":
                f[col][a:b] = f[col][a - 1]
            elif code == "SPIKE":
                f[col][a] = f[col][a] * (1.6 + .3 * sev) + 5
            else:
                size = .06 * sev * np.nanmedian(f[col])
                f[col][a:b] += np.linspace(0, size, b - a)
        if fam == 1:  # the flow computer works from what its sensors read
            f["F4"] = v["C"] * np.sqrt(f["F1"] * f["F2"])
            f["F5"] = previous_contract_day_average(f["F4"], base, v["rate0"])
        for col, a, b in blanks:
            for c in [col] + (["F4"] if fam == 1 else []):
                f[c][a:b] = np.nan
        if fam == 1:
            s = {"S1": np.where(down, "SHUT_IN", "FLOWING"), "B1": np.where(f["F6"] < 12.2, "true", "false")}
        elif fam == 2:
            s = {"S1": np.where(v["idle"], "IDLE", np.where(down, "DOWN", "PUMPING")),
                 "S2": np.where(v["hand"], "HAND", "AUTO"), "B1": np.where(v["alarm"], "true", "false")}
        else:
            s = {"S1": np.where(down, "DOWN", "RUNNING"), "S2": np.where(down, v["code"], "NONE"),
                 "B1": np.where(v["esd"], "true", "false")}
        stamp = base + pd.to_timedelta(rng.integers(0, 31, n), unit="s")
        out = {"dateTime": stamp.strftime("%Y-%m-%d %H:%M:%S")[keep]}
        for c in COLS[fam]:
            out[c] = text(f[c][keep]) if c[0] == "F" else s[c][keep]
        pd.DataFrame(out).to_csv(data / f"{dev}.csv", index=False, lineterminator="\n")
        rows += int(keep.sum())

    pd.DataFrame(key, columns=["eventId", "deviceId", "kind", "type", "startTime", "endTime", "severity",
                               "fieldsAffected", "causedByEventId"]).to_csv(
        key_dir / "key.csv", index=False, lineterminator="\n")
    check(data)
    print(f"Files written: {len(ALL_DEVICES)}, rows written: {rows}")


def check(data):
    if len(list(data.glob("*.csv"))) != 53:
        sys.exit("Check failed: expected 53 files")
    for dev in ALL_DEVICES:
        df = pd.read_csv(data / f"{dev}.csv")
        t = pd.to_datetime(df["dateTime"], format="%Y-%m-%d %H:%M:%S")
        nums = df[[c for c in df.columns if c[0] == "F"]]
        if list(df.columns) != ["dateTime"] + COLS[family(dev)]:
            sys.exit(f"Check failed: header of {dev}")
        if not (t.is_monotonic_increasing and t.is_unique):
            sys.exit(f"Check failed: timestamps of {dev}")
        if np.isinf(nums.to_numpy(float)).any():
            sys.exit(f"Check failed: infinite value in {dev}")
        if family(dev) == 2 and not nums[["F2", "F5"]].stack().between(0, 100).all():
            sys.exit(f"Check failed: percentage out of range in {dev}")


if __name__ == "__main__":
    main()

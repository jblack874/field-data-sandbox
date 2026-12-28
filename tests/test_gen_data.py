"""The generated data and answer key must match the shared contract."""
import hashlib
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "gen_data.py"
FAULTS = {"GAS_INTERFERENCE", "PUMP_WEAR", "TUBING_LEAK", "PARTED_RODS", "MOTOR_OVERLOAD", "STUCK_VALVE",
          "METER_FREEZE", "LIQUID_LOADING", "BEARING_WEAR", "OIL_PRESSURE_LOSS", "COOLING_FAULT", "COMPRESSOR_TRIP"}


def generate(folder, seed):
    folder.mkdir()
    out = subprocess.run([sys.executable, str(SCRIPT), "--seed", str(seed)], cwd=folder, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert str(seed) not in out.stdout
    body = b"".join(p.read_bytes() for p in sorted((folder / "data").glob("*.csv")))
    return pd.read_csv(folder / "answer_key" / "key.csv", dtype=str), hashlib.sha256(body).hexdigest()


@pytest.mark.parametrize("seed", [1, 2])
def test_key_matches_contract(tmp_path, seed):
    key, first = generate(tmp_path / "a", seed)
    _, second = generate(tmp_path / "b", seed)
    assert first == second
    main = key[key.causedByEventId.isna()]
    faults = main[main.kind == "FAULT"]
    assert 40 <= len(faults) <= 60
    assert (faults.startTime >= "2026-06-22").sum() >= 40
    counts = faults.type.value_counts()
    assert set(counts.index) == FAULTS and counts.min() >= 2
    assert 15 <= (main.kind == "DATA_PROBLEM").sum() <= 25
    assert 10 <= (main.kind == "DECOY").sum() <= 15
    ids = faults.deviceId.astype(int)
    assert 25 - (ids[ids < 30000] % 100).nunique() >= 6

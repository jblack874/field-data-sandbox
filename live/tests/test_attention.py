"""Compare each closed bar with the independently computed Workbench alarm."""
import json

import numpy as np

from calc.beta_attention import compute_attention
from live.bars import FIFTEEN
from live.state import BetaState


def live_alarm(values, restart_after):
    state = BetaState()
    actual = []
    for i, value in enumerate(values):
        close = (i + 1) * FIFTEEN
        result = state.step(close, None if np.isnan(value) else float(value))
        actual.append(result["B33"])
        if i in restart_after:
            saved = json.loads(json.dumps(state.save(), allow_nan=False))
            state = BetaState().load(saved)
            assert state.step(close, -999.) is None
            assert state.step(close - FIFTEEN, 999.) is None
            assert state.save() == saved
    expected = compute_attention(values)["B33"]
    np.testing.assert_array_equal(np.asarray(actual, dtype=float), expected)
    return actual


def test_attention_rolls_past_both_windows_and_recovers_from_frozen_input():
    # Tied values and two separate falls after the 30-day window starts sliding.
    x = np.round(200 + np.random.default_rng(9).normal(0, .4, 4100), 1)
    x[1600:1602] = x[2050:2066] = x[2900:2917] = np.nan
    x[1950:1980] += 10
    x[3050:3080] -= 14
    x[3700:3725] -= 20
    x[3710] = np.nan
    x[3800:3850] = 245
    alarm = live_alarm(x, {335, 1055, 1950, 2060, 2879, 2916, 3055, 3710, 3811, 3849})
    assert alarm[0] is None
    for start in (1950, 3050, 3700):
        assert alarm[start:start + 2] == [False, True]
    assert alarm[3710] is None
    # Thirteen identical closes span three hours. The frozen veto clears B33.
    assert alarm[3811:3813] == [True, False]
    assert not any(alarm[3812:3850])


def test_either_input_can_qualify_and_an_unknown_bar_pauses_entry():
    x = 200 + np.random.default_rng(13).normal(0, .4, 1450)
    x[800:822] += 20  # RSI is ready before Distance has enough history.
    x[1200:1217] = np.nan  # Over four hours forces RSI to start over.
    x[1229:1251] -= 20  # Distance is ready but RSI is still warming up.
    x[1380:1410] += 20
    x[1381] = np.nan  # Pause the pending hold across a checkpoint.
    alarm = live_alarm(x, {800, 1216, 1229, 1381})
    assert alarm[800:802] == [False, True]
    assert alarm[1229:1231] == [False, True]
    assert alarm[1380:1382] == [False, None]
    assert all(v is None for v in alarm[1381:1394])
    assert alarm[1394]


def test_volume_clock_does_not_run_time_based_alarm():
    state = BetaState(time_bars=False)
    assert "B33" not in state.step(1, 5.)
    assert "attention" not in state.save()

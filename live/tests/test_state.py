import json

import numpy as np
import pytest

from live.state import BetaState, OUTPUTS, Rarity, batch_results


@pytest.mark.parametrize("shape", ["walk", "plateau", "rounded", "tiny", "flat"])
def test_default_beta_matches_workbench_after_gaps_and_json_restart(shape):
    x = 100 + np.random.default_rng(5).normal(0, 1, 4200).cumsum()
    if shape == "plateau":
        x = (np.arange(len(x)) // 50 % 8).astype(float)
    if shape == "rounded":
        x = np.round(x, -1)
    if shape == "tiny":
        x *= 5e-12
    if shape == "flat":
        x[:] = 7
    x[120:122] = x[400:416] = x[1000:1017] = np.nan
    x[1300:1500] = x[1299]
    source = batch_results(x)
    assert set(source) == set(OUTPUTS)
    state = BetaState()
    rows = []
    for i, v in enumerate(x):
        rows.append(state.step(i, v))
        if i in (0, 5, 20, 40, 120, 410, 1016, 1347, 3300):
            saved = json.loads(json.dumps(state.save(), allow_nan=False))
            state = BetaState().load(saved)
            assert state.step(i, -19) is None and state.step(i - 1, 233) is None
            assert state.save() == saved
    for key, expected in source.items():
        got = np.asarray([r[key] for r in rows], float)
        np.testing.assert_allclose(got, expected, atol=1e-9, rtol=0, equal_nan=True, err_msg=key)
    if shape == "walk":
        assert all(np.isfinite(values).any() for values in source.values())
        assert rows[416]["move_size"] is not None
        assert rows[1017]["move_size"] is rows[1057]["kalman_speed"] is None
        assert rows[1058]["kalman_speed"] is not None


@pytest.mark.parametrize("side, expected", [("both", 5.), ("low", 10.), ("high", 1.)])
def test_rarity_ages_slots_counts_ties_and_includes_current(side, expected):
    rank = Rarity(21, side)
    for item in [None] + list(range(19)):
        assert rank.step(item) is None
    assert rank.step(0) == expected
    assert rank.step(None) is None
    assert rank.step(None) is None
    assert rank.step(0) is None

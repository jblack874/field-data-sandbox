"""Partials against answers known in advance, and Pseudo-RSI near its limits."""
import numpy as np
import pytest

from calc.partials import fit, leftover, pseudo_rsi


def wander(rng, size, n=3000):
    out = np.zeros(n)
    for i in range(1, n):
        out[i] = 0.97 * out[i - 1] + rng.normal(0, size)
    return out


@pytest.fixture(scope="module")
def linked():
    rng = np.random.default_rng(1)
    x, z = wander(rng, 1), wander(rng, 2)
    z = z + 0.6 * x
    return x, z, 100 + 0.8 * x - 0.3 * z + rng.normal(0, 0.1, len(x))


def test_a_partial_holds_the_third_stream_still(linked):
    x, z, y = linked
    bx, bz, share = (np.nanmean(a[1000:]) for a in fit(y, x, z, 672, 4))
    assert (bx, bz) == (pytest.approx(0.8, abs=0.01), pytest.approx(-0.3, abs=0.01)) and share > 95
    alone = np.nanmean(fit(y, x, None, 672, 4)[0][1000:])
    assert alone == pytest.approx(0.8 - 0.3 * 0.6, abs=0.06)  # without z, x takes the blame for z's share


def test_no_answer_when_there_is_nothing_to_measure(linked):
    x, _, y = linked
    assert np.isnan(fit(y, x, 2 * x, 672, 4)[0]).all()  # two drivers that move as one
    assert np.isnan(fit(y, np.full(len(y), 5.0), None, 672, 4)[0]).all()  # a driver that never moves


def test_leftover_shows_a_fault_the_stream_itself_hides(linked):
    x, z, y = linked
    y = y.copy()
    y[2500:] -= 3
    left = leftover(y, x, z, 672, 4)
    assert np.nanstd(left[1500:2500]) < 0.2 and np.nanmean(left[2500:2510]) == pytest.approx(-3, abs=0.2)
    assert np.std(y[1500:2500]) > 2  # the fault is about the size of its everyday wander


def test_pseudo_rsi_gets_harder_to_move_and_stays_inside():
    rng = np.random.default_rng(3)
    x = np.cumsum(rng.normal(0, 1, 300))
    x = np.r_[x, x[-1] + 2.0 * np.arange(1, 41)]
    at = pseudo_rsi(x)[300:]
    gains = np.diff(at)
    assert (gains > 0).all() and gains[0] > 5 * gains[-1] and at[-1] < 100
    assert np.nanmin(pseudo_rsi(x)) > 0
    scaled = pseudo_rsi(1000 * x)
    np.testing.assert_allclose(scaled[300:], at)  # counted in the stream's own steps, so units do not matter


def test_the_slugging_well_gives_back_its_own_answers():
    """Tubing pressure swings with every slug, so a 12 psi fault hides in it. Take the slug out and the fault stands alone."""
    from calc.testbench import FAULT, PER_CP, PER_Q, build
    f, meta = build(1780272000000, 1344)
    y, x, z = (f[n].to_numpy() for n in ("BT_SLUG_TP", "BT_SLUG_CP", "BT_SLUG_Q"))
    tag = next(t for t in meta["tags"] if t["name"] == "BT_SLUG_TP")
    at = (tag["events"][0]["start"] - meta["start"]) // meta["step"]
    bx, bz, share = fit(y, x, z, 672, 4)
    assert bx[at - 1] == pytest.approx(PER_CP, abs=0.03) and bz[at - 1] == pytest.approx(PER_Q, abs=0.01) and share[at - 1] > 95
    left = leftover(y, x, z, 672, 4)
    assert np.nanstd(left[at - 300:at]) < 0.6 and np.mean(left[at:at + 24]) == pytest.approx(FAULT, abs=1)
    assert np.std(y[at - 300:at]) > 7

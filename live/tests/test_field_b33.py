"""Check the startup boundary against the actual sample clock and the batch formula."""
from dataclasses import replace

import numpy as np
import pytest

from calc.beta_attention import compute_attention
from live import generator
from live.bars import FIFTEEN
from live.contract import Reading
from live.worker import Worker


def test_field_history_partial_quarter_and_restart_during_hold(tmp_path, monkeypatch):
    # Two, five and thirty second cadences. TP and CP already have 48 full warm-up bars.
    shocks = {"20001.F3": .5, "20003.F7": 1.5, "20003.F8": 1., "10001.F3": .5}
    monkeypatch.setattr(generator, "FIELD_STREAMS", frozenset(shocks))
    source = generator.Generator()
    boundary = 1780272000000
    start = boundary + FIFTEEN - 40_000
    count = 37 * 96
    live = [[] for _ in range(12)]
    history, expected = {}, {}
    for name, factor in shocks.items():
        step = generator.STREAMS[name].interval_s * 1000
        values = []
        for i in range(-count, len(live)):
            end = boundary + (i + 1) * FIFTEEN
            sample, = source.readings(end - step, end, streams={name})
            if 0 <= i < 3:
                sample = replace(sample, value=sample.value * factor)
            if i >= 0:
                live[i].append(sample)
            values.append(sample.value)
        history[name] = values[:count]
        expected[name] = compute_attention(np.array(values))["B33"][count:].tolist()
        assert expected[name][:2] == [0., float(factor != 1.)]
        assert expected[name][-1] == 0.

    path = tmp_path / "field.db"
    with Worker(path, start) as worker:
        worker.prewarm()
        assert not worker.store.events()
        for name, closes in history.items():
            alarm = worker.beta[name, "TIME_15M"].attention
            assert alarm.momentum.seen == count - 1
            assert list(alarm.closes.slots) == closes[-7 * 96:]
        worker.ingest(live[0], boundary + FIFTEEN)
        assert all(worker.store.attention(s)["B33"] is False for s in shocks)

    with Worker(path) as worker:
        before = worker.store.writes()
        worker.prewarm()
        assert worker.store.writes() == before
        for i, rows in enumerate(live[1:], 1):
            worker.ingest(rows, boundary + (i + 1) * FIFTEEN)
            for name in shocks:
                assert worker.store.attention(name)["B33"] is bool(expected[name][i])
        for name, factor in shocks.items():
            events = [e["kind"] for e in worker.store.events() if e["rule"] == "B33/" + name]
            assert events == (["enter", "exit"] if factor != 1. else [])
        # This sparse input omits other streams on purpose. Verify all saved bars and results.
        audit = worker.audit()
        assert audit["bad_bars"] == audit["bad_results"] == audit["b33_mismatches"] == 0
        assert audit["b33_field_streams_known"] == len(shocks)
        assert audit["b33_known_live"] == len(shocks) * len(live)


def test_upgrade_running_worker_then_replay_from_unseeded_midnight(tmp_path, monkeypatch):
    stream = "20003.F7"
    monkeypatch.setattr(generator, "FIELD_STREAMS", frozenset({stream}))
    midnight = 1780272000000
    start = midnight - 2 * FIFTEEN
    path = tmp_path / "upgrade.db"
    rows = []
    for i in range(5):
        end = start + (i + 1) * FIFTEEN
        sample, = generator.Generator().readings(end - 5000, end, streams={stream})
        rows.append(replace(sample, value=sample.value * .5))

    # The original clock and a daily snapshot already exist when the launcher upgrades.
    cut = midnight + FIFTEEN
    with Worker(path, start) as old:
        old.ingest(rows[:3], cut)
        assert old.store.attention(stream)["B33"] is None
    with Worker(path) as worker:
        worker.prewarm()
        assert worker.until_ms == cut and worker.total == 3
        assert worker.store.attention(stream) == dict(close_ts=cut, B33=True, active=False)
        assert not worker.store.events()
        worker.ingest(rows[3:], cut + 2 * FIFTEEN)
        assert worker.store.attention(stream)["active"]
    with Worker(path) as worker:
        # Correct a post-midnight reading, forcing a rebuild from the old snapshot.
        worker.ingest([replace(rows[2], value=rows[2].value + .1)])
        assert [(e["kind"], e["ts"]) for e in worker.store.events()
                if e["rule"] == "B33/" + stream] == [("enter", cut + FIFTEEN)]
        assert worker.audit()["bad_results"] == 0


def test_concurrent_prewarm_invalidates_a_cold_writer(tmp_path, monkeypatch):
    stream = "20003.F7"
    monkeypatch.setattr(generator, "FIELD_STREAMS", frozenset({stream}))
    start = 1780272000000
    path = tmp_path / "shared.db"
    with Worker(path, start) as first, Worker(path) as stale:
        first.prewarm(bars=1)
        assert stale.until_ms == first.until_ms
        with pytest.raises(RuntimeError, match="Another worker"):
            stale.prewarm()
        with pytest.raises(RuntimeError, match="Another worker"):
            stale.ingest([Reading(stream, start, 120.)], start + FIFTEEN)
        assert first.store.latest() == start


def test_replay_preserves_published_pre_seed_edges_and_latch(tmp_path, monkeypatch):
    stream = "20003.F7"
    monkeypatch.setattr(generator, "FIELD_STREAMS", frozenset({stream}))
    midnight = 1780272000000
    count = 12 * 96
    start = midnight - count * FIFTEEN
    _, values = next(generator.Generator().prior_closes(midnight + 8 * FIFTEEN, count + 8))
    rows = [Reading(stream, start + i * FIFTEEN, x * .5 if count <= i < count + 2 else x)
            for i, x in enumerate(values)]
    path = tmp_path / "old-edges.db"
    cut = midnight + 2 * FIFTEEN
    with Worker(path, start) as old:
        old.ingest(rows[:count + 2], cut)
        assert old.store.attention(stream)["active"]
    with Worker(path) as worker:
        worker.prewarm()
        worker.ingest(rows[count + 2:], midnight + 8 * FIFTEEN)
        prior = [e for e in worker.store.events() if e["rule"] == "B33/" + stream]
        assert [e["kind"] for e in prior] == ["enter", "exit"]
        assert prior[0]["ts"] == cut
        # Rewind behind the original entry and across the upgrade while the alarm is open.
        worker.ingest([replace(rows[count], value=rows[count].value + .1)])
        assert [e for e in worker.store.events() if e["rule"] == "B33/" + stream] == prior
        assert worker.audit()["bad_results"] == 0

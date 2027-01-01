"""Exercise commits, startup reconstruction, late corrections, feed resumption and the independent audit."""
from dataclasses import replace

import pytest

from live.bars import FIFTEEN, TimeBars
from live.contract import Reading
from live.generator import Generator
from live.state import BetaState
from live.store import Reader
from live.worker import Worker

START = 1780272000000


def test_restart_in_partial_buckets_and_timers_preserves_every_table(tmp_path):
    start = START - 27000
    end = START + 47000
    paths = [tmp_path / f"run{i}.db" for i in range(2)]
    dumps = []
    for index, path in enumerate(paths):
        with Worker(path, start, quick=True) as w:
            w.trigger("hard_drop", start, 135000)
            w.trigger("lost", start + 5000, 20000)
            if index:
                w.tick(start + 17001)
            else:
                w.tick(end)
        if index:
            for cut in [START, START + 10000, START + 20415, end]:
                with Worker(path) as w:
                    w.tick(cut)
        with Worker(path) as w:
            assert w.until_ms == end
            assert w.tick(start)["readings"] == 0
            assert any(e["state"] == "LOW" for e in w.store.events())
            dumps.append(w.store.table_dump())
    assert dumps[0] == dumps[1]
    with Reader(paths[0]) as reader:
        first = reader.frames(["20003.F7", "90001.BT_LOST"], start - 1, 4)
        assert len(first) == 4 and any(r["values"]["90001.BT_LOST"] is None for r in first)
        second = reader.frames(["20003.F7"], first[-1]["time"], 1)
        assert second[0]["time"] > first[-1]["time"]


def test_an_hour_replayed_twice_is_a_no_op_including_volume_carry(tmp_path):
    end = START + 3600000
    rows = Generator().readings(START, end, streams={"10003.F4", "20003.F7", "20003.F8"})
    path = tmp_path / "hour.db"
    with Worker(path, START) as w:
        w.ingest(rows, end)
        original = w.store.table_dump()
        assert len(w.beta) == 4
    for _ in range(2):
        with Worker(path) as w:
            assert w.ingest(rows, end)["readings"] == 0
            assert w.store.table_dump() == original


def test_late_close_rebuilds_following_results_just_like_on_time(tmp_path):
    end = START + 60 * FIFTEEN
    # A single end-of-slot measurement in each time bar. Preload through an actual JSON restart.
    rows = [Reading("20003.F7", t - 5000, 160. + (i % 13)) for i, t in
            enumerate(range(START + FIFTEEN, end + 1, FIFTEEN))]
    correct = rows.copy()
    correct[42] = replace(rows[42], value=130.)
    path = tmp_path / "late.db"
    with Worker(path, START) as w:
        w.ingest(rows, end)
        wrong = w.beta[("20003.F7", "TIME_15M")].save()
    with Worker(path) as w:
        w.ingest([correct[42]])
        assert w.beta[("20003.F7", "TIME_15M")].save() != wrong
        repaired = w.store.table_dump()
    with Worker(tmp_path / "ontime.db", START) as w:
        w.ingest(correct, end)
        assert repaired == w.store.table_dump()


def test_failed_save_rolls_back_readings_state_and_cursor(tmp_path, monkeypatch):
    path = tmp_path / "fail.db"
    with Worker(path, START) as w:
        w.tick(START + 3000)
        before = w.store.table_dump()
        save = w.store.save

        def fail(*args):
            save(*args)
            raise RuntimeError("Simulated interruption")

        with monkeypatch.context() as patch:
            patch.setattr(w.store, "save", fail)
            with pytest.raises(RuntimeError):
                w.tick(START + 9000)
        assert w.until_ms == START + 3000
        assert w.store.table_dump() == before
        w.tick(START + 9000)
        after = w.store.table_dump()
    with Worker(tmp_path / "normal.db", START) as w:
        w.tick(START + 9000)
        assert w.store.table_dump() == after


def test_prior_bars_produce_numeric_values_and_audit_identifies_errors(tmp_path, monkeypatch):
    with Worker(tmp_path / "audit.db", START) as w:
        warm = w.prewarm()
        assert warm["bars"] == 240 and warm["readings"] == 43200
        assert w.prewarm() == warm
        # A compact external batch deliberately omits other streams. The recount must detect that too.
        samples = w.generator.readings(START, START + FIFTEEN, streams={"20003.F7", "20003.F8"})
        w.ingest(samples, START + FIFTEEN)
        report = w.audit()
        assert report["live_numeric_results"] > 0 and report["missing"] > 0
        assert report["bad_results"] == report["bad_bars"] == 0
        original_advance, original_step = TimeBars.advance, BetaState.step

        def broken_bar(self, end):
            return [replace(bar, high=9999.) for bar in original_advance(self, end)]

        def broken_signal(self, ts, value):
            return dict(original_step(self, ts, value), rsi=500.)

        with monkeypatch.context() as patch:
            patch.setattr(TimeBars, "advance", broken_bar)
            patch.setattr(BetaState, "step", broken_signal)
            w.ingest([Reading("20003.F7", START + FIFTEEN, 199.)], START + 2 * FIFTEEN)
        report = w.audit()
        assert report["bad_results"] == report["bad_bars"] == 1


def test_late_repair_after_midnight_keeps_prior_calculated_rows(tmp_path):
    start = START - 20000
    end = START + 100000
    rows = Generator().readings(start, end, streams={"20003.F7", "20003.F8", "10003.F4"})
    change = next(i for i, r in enumerate(rows) if r.ts == START + 5000 and r.stream == "20003.F7")
    repaired = rows.copy()
    repaired[change] = replace(repaired[change], value=135.)
    with Worker(tmp_path / "late.db", start) as w:
        w.ingest(rows, end)
        assert w.store.replay_start(rows[change].ts) == START
        w.ingest([repaired[change]])
        got = w.store.table_dump()
    with Worker(tmp_path / "normal.db", start) as w:
        w.ingest(repaired, end)
        assert w.store.table_dump() == got


def test_second_writer_cannot_overwrite_newer_data(tmp_path):
    path = tmp_path / "shared.db"
    with Worker(path, START) as first, Worker(path, START) as stale:
        first.tick(START + 3000)
        before = first.store.table_dump()
        with pytest.raises(RuntimeError, match="Another worker"):
            stale.tick(START + 5000)
        assert first.store.table_dump() == before

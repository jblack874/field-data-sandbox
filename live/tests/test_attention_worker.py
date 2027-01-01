"""Exercise B33 from unseeded raw inputs through SQLite and daily replay."""
from dataclasses import replace

import numpy as np

from calc.beta_attention import compute_attention
from live.bars import FIFTEEN
from live.contract import Reading
from live.store import DAY, Reader
from live.worker import Worker


START = 1780272000000
MIDNIGHT = START + 12 * DAY
CUT = (MIDNIGHT - START) // FIFTEEN
STREAM = "20003.F7"


def history(extra):
    # One measurement at the start of each slot. The second low bar closes at midnight.
    values = 150 + np.sin(np.arange(CUT + extra) / 7)
    values[CUT - 2:CUT + 8] -= 20
    values[CUT + 54:CUT + 69] += 20
    return [Reading(STREAM, START + i * FIFTEEN, float(v)) for i, v in enumerate(values)]


def transitions(reader):
    return [(e["ts"], e["kind"]) for e in reader.events() if e["rule"] == "B33/" + STREAM]


def test_live_attention_opens_and_clears_once_per_episode_at_bar_close(tmp_path):
    rows = history(96)
    alarm = compute_attention(np.array([r.value for r in rows]))["B33"]
    expected = []
    active = False
    for row, value in zip(rows, alarm):
        if np.isfinite(value) and bool(value) != active:
            active = bool(value)
            expected.append((row.ts + FIFTEEN, "enter" if active else "exit"))
    assert [kind for _, kind in expected] == ["enter", "exit", "enter", "exit"]
    assert expected[0][0] == MIDNIGHT

    path = tmp_path / "episodes.db"
    with Worker(path, START) as worker:
        worker.ingest(rows, rows[-1].ts + FIFTEEN)
    with Reader(path) as reader:
        assert transitions(reader) == expected
        assert reader.attention(STREAM)["active"] is False
        for event in reader.events():
            if event["rule"] == "B33/" + STREAM:
                assert event["state"] == ("ATTENTION" if event["kind"] == "enter" else "NORMAL")


def test_correction_at_midnight_preserves_prior_bar_alarm_across_restart(tmp_path):
    rows = history(4)
    end = rows[-1].ts + FIFTEEN
    with Worker(tmp_path / "clean.db", START) as clean:
        clean.ingest(rows, end)
        expected = transitions(clean.store)
        assert expected[0] == (MIDNIGHT, "enter")
        reference = clean.store.table_dump()

    # Restart with one qualifying close, then again with an open alarm.
    path = tmp_path / "repaired.db"
    with Worker(path, START) as worker:
        worker.ingest(rows[:CUT - 1], MIDNIGHT - FIFTEEN)
    with Worker(path) as worker:
        worker.ingest([rows[CUT - 1]], MIDNIGHT)
        assert transitions(worker.store) == [(MIDNIGHT, "enter")]
    with Reader(path) as reader:
        state = reader.attention(STREAM)
        assert state["close_ts"] == MIDNIGHT and state["B33"] is True and state["active"]
    with Worker(path) as worker:
        # This bad reading belongs to the next bar and causes a spurious clear.
        worker.ingest([replace(rows[CUT], value=190.), *rows[CUT + 1:]], end)
        assert transitions(worker.store) != expected
        worker.ingest([rows[CUT]])
        assert transitions(worker.store) == expected
        assert worker.store.table_dump() == reference
    with Worker(path) as worker:
        assert worker.ingest(rows[CUT - 1:])["readings"] == 0
        assert worker.store.table_dump() == reference


def test_legacy_checkpoint_rebuilds_from_bars_without_historical_events(tmp_path, monkeypatch):
    """A pre-B33 database and its midnight anchors can outlive seven days of raw samples."""
    from live.rules import Rules
    from live.state import BetaState

    def without(method, key):
        def wrapped(*args, **kwargs):
            saved = method(*args, **kwargs)
            saved.pop(key, None)
            return saved
        return wrapped

    path = tmp_path / "legacy.db"
    rows = history(5)
    with monkeypatch.context() as patch:
        patch.setattr(BetaState, "save", without(BetaState.save, "attention"))
        patch.setattr(BetaState, "step", without(BetaState.step, "B33"))
        patch.setattr(Rules, "save", without(Rules.save, "attention"))
        with Worker(path, START) as worker:
            worker.ingest(rows[:CUT], MIDNIGHT)
            assert worker.store.attention(STREAM)["B33"] is None

    with Worker(path) as worker:
        assert not transitions(worker.store)
        assert worker.store.attention(STREAM) == dict(close_ts=MIDNIGHT, B33=True, active=False)
        audit = worker.audit()
        assert audit["b33_checked"] == CUT and audit["b33_known_live"] > 0
        assert audit["bad_results"] == audit["b33_mismatches"] == 0
        worker.ingest(rows[CUT:], rows[-1].ts + FIFTEEN)
        assert transitions(worker.store) == [(MIDNIGHT + FIFTEEN, "enter")]
        # Replay from a pre-upgrade snapshot with a harmless change in an early slot.
        worker.ingest([replace(rows[CUT], value=rows[CUT].value + .01)])
        assert transitions(worker.store) == [(MIDNIGHT + FIFTEEN, "enter")]
        assert worker.audit()["bad_results"] == 0
    with Worker(path) as worker:
        assert worker.store.writes() == 0
        assert worker.store.attention(STREAM)["active"]
        # A correction before the upgrade cannot move the first event into the past.
        old = rows[CUT - 96]
        worker.ingest([replace(old, value=old.value + .01)])
        assert transitions(worker.store) == [(MIDNIGHT + FIFTEEN, "enter")]


def test_attention_obeys_end_of_bar_quality_and_pauses_during_gap(tmp_path):
    rows = [replace(r, stream="90001.BT_SHUT_IN") for r in history(5)]
    # A status change at midnight must not suppress the previous bar's alarm.
    status = Reading("90001.BT_STATUS", MIDNIGHT, "SHUT IN")
    with Worker(tmp_path / "planned.db", START) as worker:
        worker.ingest(rows[:CUT + 1] + [status], MIDNIGHT + FIFTEEN)
        stream = rows[0].stream
        edges = [(e["ts"], e["kind"]) for e in worker.store.events() if e["rule"] == "B33/" + stream]
        assert edges == [(MIDNIGHT, "enter"), (MIDNIGHT + FIFTEEN, "exit")]
        assert worker.store.attention(stream) == dict(close_ts=MIDNIGHT + FIFTEEN, B33=True, active=False)

    with Worker(tmp_path / "gap.db", START) as worker:
        worker.ingest(rows[:CUT], MIDNIGHT)
        worker.ingest([replace(rows[CUT], value=None)], MIDNIGHT + FIFTEEN)
        assert worker.store.attention(stream) == dict(close_ts=MIDNIGHT + FIFTEEN, B33=None, active=True)


def test_audit_detects_false_normal_instead_of_unknown(tmp_path):
    with Worker(tmp_path / "audit.db", START) as worker:
        assert worker.store.attention(STREAM) is None
        worker.ingest([Reading(STREAM, START, 120.)], START + FIFTEEN)
        assert worker.store.attention(STREAM) == dict(close_ts=START + FIFTEEN, B33=None, active=False)
        with worker.store.transaction():
            worker.store.db.execute("UPDATE results SET outputs=json_set(outputs, '$.B33', json('false'))")
        audit = worker.audit()
        assert audit["b33_checked"] == audit["b33_mismatches"] == audit["bad_results"] == 1
        assert audit["b33_known_live"] == 0

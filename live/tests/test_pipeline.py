import json
from collections import Counter
from types import SimpleNamespace

import pytest

from live.adapters import LocalMirror, LocalQueue
from live.adapters.kafka import KafkaQueue
from live.adapters.redis import RedisMirror
from live.align import Aligner, asof
from live.bars import FIFTEEN, TimeBars, VolumeBars
from live.calculated import Calculated
from live.contract import Reading
from live.generator import Generator, STREAMS
from live.rules import CONFIG, Rule, Rules


def test_catalog_and_chunk_independent_generator():
    field = [s for s in STREAMS.values() if s.device != "90001"]
    assert Counter(s.interval_s for s in field) == {2: 87, 5: 178, 30: 243}
    assert len(STREAMS) == 522
    g = Generator()
    g.trigger("lost", 10000, 30000)
    g.trigger("shut_in", 10000, 30000)
    rows = g.readings(0, 60000)
    assert rows == g.readings(0, 13457) + g.readings(13457, 60000)
    assert len(rows) == 5400 and len({(r.stream, r.ts) for r in rows}) == 5400
    assert Reading("90001.BT_LOST", 10000, None) in rows
    assert Reading("90001.BT_STATUS", 10000, "SHUT IN") in rows
    with pytest.raises(ValueError):
        g.trigger("unknown", 0, 1)


def test_plan_section_four_with_paused_qualification_and_wall_time_notify():
    # Keep the original timer example independent of deployed signal rules.
    rule = Rule(dict(name="timer_fixture", state="HIGH", direction="high",
                     enter=100, enter_for="30s", clear=85, clear_for="20s",
                     notify_after="60s"), "fixture", 10000)
    values = [80, 105, 110, 120, 130, 90, None, 95, 120, 125, 84, 80, 90, 84, 82, 80]
    got = []
    for i, value in enumerate(values):
        events = rule.step(i * 10000, value)
        assert rule.state == ("HIGH" if 4 <= i < 15 else "NORMAL")
        got.extend((e.ts // 1000, e.kind) for e in events)
    assert got == [(40, "enter"), (100, "notify"), (150, "exit")]
    states = []
    for i, v in enumerate([101, None, 101, 101, 101, 84, None, 84, 84]):
        rule.step(i * 10000 + 200000, v)
        states.append(rule.state)
    assert states == ["NORMAL"] * 4 + ["HIGH"] * 4 + ["NORMAL"]


def test_only_test_bench_has_fixed_limits_and_retired_timers_do_not_resume():
    assert [spec["name"] for spec in CONFIG["rules"]] == ["test_drop"]
    rules = Rules()
    assert set(rules.rules) == {"90001.BT_HARD_DROP", "90001.BT_V_SNAP", "90001.BT_STEADY"}
    saved = rules.save()
    saved["timers"]["20003.DP_AVG"] = dict(active=True, entered=0)
    saved["timers"]["90001.BT_HARD_DROP"] = dict(active=True, entered=0)
    rules.load(saved)
    assert "20003.DP_AVG" not in rules.save()["timers"]
    events = []
    for ts in range(0, 450000, 5000):
        derived, changes = rules.step(ts, [Reading("20003.F7", ts, 250),
                                           Reading("20003.F8", ts, 90),
                                           Reading("90001.BT_HARD_DROP", ts, 180)])
        events.extend((e.rule, e.kind) for e in changes)
    assert derived == [Reading("20003.DP_AVG", ts, 160)]
    assert events == [("test_drop/90001.BT_HARD_DROP", "notify")]


def test_status_precedence_and_one_outage_alert_per_device():
    rules = Rules(quick=True)
    events = []
    for ts in range(0, 40000, 5000):
        new = [Reading("90001.BT_SHUT_IN", ts, None), Reading("90001.BT_STATUS", ts, "SHUT IN"),
               Reading("90001.BT_FROZEN", ts, 10.), Reading("90001.BT_LOST", ts, None),
               Reading("90001.BT_GAPS", ts, None)]
        events.extend(rules.step(ts, new)[1])
        if ts == 0:
            assert rules.signals["90001.BT_LOST"].status == "BRIEF_GAP"
        saved = json.loads(json.dumps(rules.save(), allow_nan=False))
        rules = Rules(quick=True)
        rules.load(saved)
    assert [(e.state, e.kind) for e in events] == [
        ("EXPECTED_DOWN", "enter"), ("NO_SIGNAL", "signal_lost"), ("FROZEN", "enter")]
    assert rules.signals["90001.BT_SHUT_IN"].status == "EXPECTED_DOWN"


def test_age_arrival_and_null():
    changes = [(Reading("slow", 0, 1), 0), (Reading("slow", 5000, 2), 16000)]
    assert asof(changes, 15000, 15000).value == 1
    assert asof(changes, 15001, 15000) is None
    assert asof(changes, 16000, 15000).value == 2
    aligned = Aligner({"slow": 5})
    aligned.put(changes[0][0])
    assert aligned.value("slow", 15000) == 1
    assert aligned.value("slow", 15001) is None
    aligned.put(Reading("slow", 15000, None))
    assert aligned.value("slow", 15000) is None


def test_dp_warms_up_and_restores_rolling_window():
    calc = Calculated()
    for i in range(61):
        ts = 5000 * i
        output = calc.step(ts, [Reading("20003.F7", ts, 200 + i), Reading("20003.F8", ts, 90)])
        if i < 59:
            assert output[0].value is None
        if i == 59:
            assert output[0].value == 139.5
            saved = json.loads(json.dumps(calc.save()))
            calc = Calculated()
            calc.load(saved)
    assert output[0].value == 140.5


def test_bars_half_open_and_gas_carry():
    clock = TimeBars(0)
    for t, v in enumerate([2., None, 6., 4.]):
        clock.add(Reading("A", t, v))
    assert not clock.advance(FIFTEEN - 1)
    bar, = clock.advance(FIFTEEN)
    assert (bar.open, bar.high, bar.low, bar.close, bar.mean, bar.missing_count) == (2, 6, 2, 4, 4, 1)
    meter = VolumeBars(threshold=10., interval_s=86400)
    assert meter.step(Reading("Q", 0, 6.)) == []
    assert meter.step(Reading("Q", 86400000, None)) == []
    meter = VolumeBars(10., 86400).load(json.loads(json.dumps(meter.save())))
    first, second = meter.step(Reading("Q", 172800000, 16.))
    assert first.quantity == second.quantity == 10 and meter.quantity == 2
    assert first.missing_count == 1 and second.missing_count == 0
    assert first.bar_id != second.bar_id


def test_draft_adapter_interfaces_without_services():
    sent = []
    client = SimpleNamespace(
        send=lambda topic, value, partition: sent.append(value) or SimpleNamespace(get=lambda timeout: True),
        poll=lambda **kw: {0: [SimpleNamespace(value=sent[0])]} if sent else {},
        commit=lambda: sent.pop(0))
    for queue in (LocalQueue(), KafkaQueue(client, client)):
        rows = [Reading("x", 0, None), Reading("y", 10, False)]
        queue.publish(rows)
        assert queue.take() == rows == queue.take()
        queue.commit()
        assert queue.take() is None
    data = {}
    for mirror in (LocalMirror(), RedisMirror(SimpleNamespace(get=data.get, set=data.__setitem__))):
        assert mirror.get("state") is None
        mirror.put("state", {"v": [1, None]})
        assert mirror.get("state") == {"v": [1, None]}

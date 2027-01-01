"""Run the synthetic field once a second. The database commit is also the restart boundary."""
from __future__ import annotations

import argparse
from itertools import groupby
import math
import time

from live.attention import HISTORY_BARS
from live.bars import FIFTEEN, MINUTE, TimeBars, VolumeBars
from live.contract import Reading
from live.generator import Generator, STREAMS
from live.rules import Rules
from live.state import BetaState
from live.store import DAY, Store, encode


def _metrics(total):
    return {"readings": 0, "total": total, "save_ms": 0., "opened": 0, "closed": 0, "errors": 0}


class Worker:
    def __init__(self, path, start_ms=None, *, quick=False):
        if start_ms is None:
            start_ms = int(time.time()) * 1000
        self.store = Store(path, start_ms, quick)
        self.start_ms = self.store.start_ms
        self.quick = bool(self.store.quick)
        self.generator = Generator()
        for row in self.store.injections():
            self.generator.trigger(*row)
        self._restore(self.store.until_ms, self.store.total)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        self.store.close()

    def _restore(self, until, total):
        self.until_ms, self.total = until, total
        self.rules = Rules(self.quick)
        self.volume = {}
        self.beta = {k: BetaState(time_bars=k[1] == "TIME_15M").load(v)
                     for k, v in self.store.checkpoints()}
        state = self.store.read_state()
        if state:
            self.rules.load(state["rules"])
            self.volume = {k: VolumeBars().load(v) for k, v in state["volume"].items()}
        # Two unfinished UTC buckets can be recovered from at most 15 minutes of saved readings.
        self.bars, self.minutes = TimeBars(until), TimeBars(until, MINUTE)
        for r in self.store.raw(self.bars.begin, until):
            if STREAMS[r.stream].kind == "num":
                self.bars.add(r)
                if r.ts >= self.minutes.begin:
                    self.minutes.add(r)

    def prewarm(self, bars=48):
        """Prepare the synthetic source once. External ingest stays unseeded unless requested."""
        if self.store.seeded:
            return self.store.warmup()
        if not 1 <= bars <= 2880:
            raise ValueError("Seed between 1 and 2880 full sample bars.")
        end = self.start_ms - self.start_ms % FIFTEEN
        with self.store.transaction():
            self.store.begin_tick(self.until_ms)
            fresh = self.until_ms == self.start_ms
            if fresh and not self.store.warmup()["bars"]:
                self._measured_history(end, bars)
            self.store.seed_field_history(self.generator.prior_closes(end, HISTORY_BARS))
            if fresh:
                self.store.anchor(self.start_ms)
        self.store.seeded = True
        self._restore(self.until_ms, self.total)
        return self.store.warmup()

    def _measured_history(self, end, bars):
        """Keep the original five full-sample histories for the other live calculations."""
        streams = {"20003.F7", "20003.F8", "90001.BT_STEADY", "90001.BT_GAPS", "90001.BT_HARD_DROP"}
        history, outputs, dirty = [], {}, {}
        for start in range(end - bars * FIFTEEN, end, FIFTEEN):
            samples = self.generator.readings(start, start + FIFTEEN, streams=streams)
            self.store.append(samples)
            clock = TimeBars(start)
            for r in samples:
                clock.add(r)
            for bar in clock.advance(start + FIFTEEN):
                history.append(bar)
                key = (bar.stream, bar.bar_type)
                if key not in dirty:
                    dirty[key] = BetaState()
                outputs[bar.bar_id] = dirty[key].step(bar.close_ts, bar.close)
        checkpoints = ({"stream": k[0], "bar_type": k[1], "last_close_ts": end,
                        "state_json": encode(value.save())} for k, value in dirty.items())
        self.store.save(self.start_ms, 0, {"rules": self.rules.save(), "volume": {}},
                        [], history, outputs, checkpoints, [])

    def trigger(self, event, at_ms, duration_ms):
        if at_ms < self.until_ms:
            raise ValueError("Choose an event time that has not been processed yet.")
        with self.store.transaction():
            self.store.begin_tick(self.until_ms)
            self.store.schedule(event, at_ms, duration_ms)
            self.generator.trigger(event, at_ms, duration_ms)

    def _apply(self, rows, end, stats, *, replay=False):
        derived, events, minutes, finished = [], [], [], []
        outputs, dirty = {}, {}
        if replay and self.until_ms < self.store.b33_after:
            # Reproduce the original latch before allowing new transitions through.
            for name, kind in self.store.prior_attention_edges(self.until_ms, end):
                if kind == "enter":
                    self.rules.attention.add(name)
                else:
                    self.rules.attention.discard(name)

        def publish(bars):
            for bar in bars:
                key = bar.stream, bar.bar_type
                if key not in self.beta:
                    self.beta[key] = BetaState(time_bars=bar.bar_type == "TIME_15M")
                # A single meter sample may close several ordered quantity bars.
                result = self.beta[key].step(bar.sequence or bar.close_ts, bar.close)
                if result is None:
                    continue
                finished.append(bar)
                outputs[bar.bar_id] = result
                dirty[key] = bar.close_ts
                if "B33" in result and bar.close_ts > self.store.b33_after:
                    events.extend(self.rules.close_attention(bar, result["B33"]))

        for now, group in groupby(rows, key=lambda r: r.ts):
            # A reading on the boundary belongs to the next bar, including its quality.
            publish(self.bars.advance(now))
            batch = list(group)
            calculated, changes = self.rules.step(now, batch)
            derived.extend(calculated)
            events.extend(changes)
            minutes.extend(self.minutes.advance(now))
            for r in batch:
                spec = STREAMS[r.stream]
                if spec.kind == "num":
                    self.bars.add(r)
                    self.minutes.add(r)
                if spec.tag == "Q":
                    if r.stream not in self.volume:
                        self.volume[r.stream] = VolumeBars(interval_s=spec.interval_s)
                    publish(self.volume[r.stream].step(r))
        publish(self.bars.advance(end))
        minutes.extend(self.minutes.advance(end))

        checkpoints = ({"stream": k[0], "bar_type": k[1], "last_close_ts": ts,
                        "state_json": encode(self.beta[k].save())} for k, ts in dirty.items())
        state = {"rules": self.rules.save(), "volume": {k: v.save() for k, v in self.volume.items()}}
        if not replay:
            self.store.append(rows)
        self.store.append(derived)
        self.total += len(rows)
        self.store.save(end, self.total, state, minutes, finished, outputs, checkpoints, events)
        self.until_ms = end
        stats["total"] = self.total
        if not replay:
            stats["readings"] += len(rows)
            stats["opened"] += sum(e.kind in ("enter", "signal_lost") and e.state != "EXPECTED_DOWN" for e in events)
            stats["closed"] += sum(e.kind == "exit" and e.previous != "EXPECTED_DOWN" for e in events)

    def _commit(self, rows, end, stats, late=None):
        previous, count = self.until_ms, self.total
        began = time.perf_counter()
        try:
            with self.store.transaction():
                self.store.begin_tick(previous)
                if late:
                    start = self.store.replay_start(late[0].ts)
                    retained = self.store.raw_count(start)
                    self.store.append(late)
                    self.store.rewind(start)
                    self._restore(start, count - retained)
                    while self.until_ms < previous:
                        stop = min(previous, self.until_ms + MINUTE, self.until_ms + DAY - self.until_ms % DAY)
                        self._apply(list(self.store.raw(self.until_ms, stop)), stop, stats, replay=True)
                    stats["readings"] += self.total - count
                # Finish UTC days separately even if an imported batch spans midnight.
                first = 0
                while self.until_ms < end:
                    stop = min(end, self.until_ms + DAY - self.until_ms % DAY)
                    last = first
                    while last < len(rows) and rows[last].ts < stop:
                        last += 1
                    self._apply(rows[first:last], stop, stats)
                    first = last
        except BaseException:
            self._restore(previous, count)
            raise
        stats["save_ms"] = max(stats["save_ms"], (time.perf_counter() - began) * 1000)

    def tick(self, until_ms):
        """Generate all due readings strictly before the requested watermark. Catch up in bounded chunks."""
        stats = _metrics(self.total)
        while self.until_ms < until_ms:
            end = min(until_ms, self.until_ms + MINUTE, self.until_ms + DAY - self.until_ms % DAY)
            rows = self.generator.readings(self.until_ms, end)
            self._commit(rows, end, stats)
        return stats

    def ingest(self, readings: list[Reading], until_ms=None):
        """Accept a sorted or unsorted batch. Rebuild corrections from the most recent prior checkpoint."""
        start = self.store.retained_start(self.until_ms)
        unique = {}
        for r in readings:
            spec = STREAMS.get(r.stream)
            if spec is None or r.ts < start:
                raise ValueError("Unknown stream or correction outside the available raw history.")
            if spec.kind == "num" and r.value is not None and (
                not isinstance(r.value, (float, int)) or isinstance(r.value, bool) or not math.isfinite(r.value)
            ):
                raise ValueError("Use a finite number or None for a missing reading.")
            unique[(r.ts, r.stream)] = r
        stats = _metrics(self.total)
        rows = [unique[k] for k in sorted(unique)]
        end = max(self.until_ms, until_ms or 0, rows[-1].ts + 1 if rows else 0)
        late = self.store.changed([r for r in rows if r.ts < self.until_ms])
        future = [r for r in rows if r.ts >= self.until_ms]
        if late or future or end > self.until_ms:
            self._commit(future, end, stats, late)
        return stats

    def audit(self):
        return self.store.audit()


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic live readings for the sandbox.")
    parser.add_argument("--db", default="userdata/live.db")
    args = parser.parse_args()
    try:
        with Worker(args.db) as worker:
            worker.prewarm()
            while True:
                worker.tick(int(time.time() * 1000))
                time.sleep(1)
    except KeyboardInterrupt:
        print("Live worker stopped.")


if __name__ == "__main__":
    main()

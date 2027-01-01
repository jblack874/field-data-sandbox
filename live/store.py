"""The only module that opens the live SQLite file. This file is separate from the history store."""
from __future__ import annotations

from dataclasses import asdict
from itertools import groupby
import json
import math
from pathlib import Path
import sqlite3

from live.attention import Attention
from live.bars import FIFTEEN, MINUTE, VolumeBars
from live.calculated import CALCULATED
from live.contract import Reading
from live.generator import STREAMS
from live.state import BetaState, batch_results

DAY = 86_400_000
SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE streams(stream TEXT PRIMARY KEY, device TEXT, tag TEXT, kind TEXT,
                     unit TEXT, interval_s INTEGER, calculated INTEGER) WITHOUT ROWID;
CREATE TABLE runtime(id INTEGER PRIMARY KEY, start_ms INTEGER, until_ms INTEGER, quick INTEGER, total INTEGER);
CREATE TABLE injections(event TEXT, at_ms INTEGER, duration_ms INTEGER,
                        PRIMARY KEY(at_ms, event, duration_ms)) WITHOUT ROWID;
CREATE TABLE readings(ts INTEGER, stream TEXT, value, PRIMARY KEY(ts, stream)) WITHOUT ROWID;
CREATE TABLE minutes(stream TEXT, open_ts INTEGER, low REAL, high REAL, mean REAL,
                     reading_count INTEGER, missing_count INTEGER, PRIMARY KEY(open_ts, stream)) WITHOUT ROWID;
CREATE TABLE bars(bar_id TEXT PRIMARY KEY, stream TEXT, bar_type TEXT, open_ts INTEGER, close_ts INTEGER,
                  sequence INTEGER, open REAL, high REAL, low REAL, close REAL, mean REAL,
                  reading_count INTEGER, missing_count INTEGER, quantity REAL) WITHOUT ROWID;
CREATE INDEX bars_by_stream ON bars(stream, bar_type, close_ts, sequence);
CREATE TABLE results(bar_id TEXT PRIMARY KEY, outputs TEXT) WITHOUT ROWID;
CREATE TABLE checkpoint(stream TEXT, bar_type TEXT, last_close_ts INTEGER, state_json TEXT,
                        PRIMARY KEY(stream, bar_type)) WITHOUT ROWID;
CREATE TABLE states(id INTEGER PRIMARY KEY, state_json TEXT);
CREATE TABLE events(ts INTEGER, rule TEXT, device TEXT, kind TEXT, state TEXT, previous TEXT,
                    value REAL, why TEXT, PRIMARY KEY(ts, rule, kind)) WITHOUT ROWID;
CREATE TABLE texts(ts INTEGER, rule TEXT, status TEXT CHECK(status='local_log'),
                   PRIMARY KEY(ts, rule)) WITHOUT ROWID;
CREATE TABLE snapshots(ts INTEGER PRIMARY KEY, state_json TEXT, checkpoints TEXT);
PRAGMA user_version=1;
COMMIT;
"""

# Live equivalent of Q17. Rebuild from raw samples independently of the running accumulators.
Q17 = """
WITH rebuilt AS (
  SELECT r.stream, (r.ts - ((r.ts % :width) + :width) % :width) AS start_ts,
         min(CASE WHEN r.value IS NOT NULL THEN r.ts END) AS first_ts,
         max(CASE WHEN r.value IS NOT NULL THEN r.ts END) AS last_ts,
         max(r.value) AS high, min(r.value) AS low, avg(r.value) AS mean,
         count(r.value) AS n, count(*)-count(r.value) AS missing
  FROM readings r JOIN streams s ON r.stream=s.stream
  WHERE r.ts>=:start AND r.ts<:end AND s.kind='num' AND s.calculated=0
  GROUP BY r.stream, (r.ts - ((r.ts % :width) + :width) % :width)
), stored AS (
  SELECT * FROM bars WHERE bar_type='TIME_15M' AND open_ts>=:first AND close_ts<=:end
)
SELECT a.stream, a.start_ts FROM rebuilt a
LEFT JOIN stored b ON b.stream=a.stream AND b.open_ts=a.start_ts
LEFT JOIN readings f ON f.stream=a.stream AND f.ts=a.first_ts
LEFT JOIN readings l ON l.stream=a.stream AND l.ts=a.last_ts
WHERE b.bar_id IS NULL OR b.open IS NOT f.value OR b.close IS NOT l.value
 OR b.close_ts!=a.start_ts+:width OR a.n!=b.reading_count OR a.missing!=b.missing_count
 OR a.low IS NOT b.low OR a.high IS NOT b.high OR (a.mean IS NULL)!=(b.mean IS NULL)
 OR abs(a.mean-b.mean)>1e-8
UNION ALL
SELECT b.stream,b.open_ts FROM stored b
LEFT JOIN rebuilt a ON a.stream=b.stream AND a.start_ts=b.open_ts
WHERE a.stream IS NULL
"""


def encode(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":"))


def _value(stream, value):
    if value is not None and stream in STREAMS and STREAMS[stream].kind == "bool":
        return bool(value)
    return value


class Reader:
    """Short read-only requests from the web process."""
    def __init__(self, path):
        self.db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
        self.db.row_factory = sqlite3.Row

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        self.db.close()

    def latest(self):
        row = self.db.execute("SELECT until_ms FROM runtime").fetchone()
        return row[0] if row else None

    def frames(self, streams, after_ms, limit=100):
        """Limit distinct timestamps, so the last sample for a timestamp cannot be cut off."""
        params = {"streams": encode(list(streams)), "after": after_ms, "limit": limit}
        rows = self.db.execute("""
            WITH wanted AS (SELECT value FROM json_each(:streams)),
            times AS (SELECT DISTINCT ts FROM readings WHERE ts>:after AND ts>=(SELECT start_ms FROM runtime) AND stream IN wanted
                      ORDER BY ts LIMIT :limit)
            SELECT ts, stream, value FROM readings WHERE ts IN times AND stream IN wanted
            ORDER BY ts, stream""", params)
        return [{"time": t, "values": {r["stream"]: _value(r["stream"], r["value"]) for r in group}}
                for t, group in groupby(rows, key=lambda r: r["ts"])]

    def attention(self, stream):
        """Last closed B33 and the local alarm latch. None means no published time bar."""
        row = self.db.execute("""
            SELECT b.close_ts, r.outputs, EXISTS(
                SELECT 1 FROM states, json_each(states.state_json, '$.rules.attention') AS active
                WHERE active.value=:stream
            ) AS active
            FROM bars b JOIN results r USING(bar_id)
            WHERE b.stream=:stream AND b.bar_type='TIME_15M'
            ORDER BY b.close_ts DESC LIMIT 1""", {"stream": stream}).fetchone()
        if row:
            return dict(close_ts=row["close_ts"], B33=json.loads(row["outputs"]).get("B33"),
                        active=bool(row["active"]))

    def events(self):
        return [dict(r, stream=r["rule"].split("/")[-1]) for r in
                self.db.execute("SELECT * FROM events ORDER BY ts,rule,kind")]


class Store(Reader):
    """One writer. All methods that change a tick participate in the caller's transaction."""
    def __init__(self, path, start_ms, quick):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        has_tables = self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone()
        if has_tables and (version != 1 or not self.db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='runtime'").fetchone()):
            self.close()
            raise ValueError("Unrecognized live database. Choose a new file and keep the existing one.")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        if not has_tables:
            self.db.executescript(SCHEMA)
        if self.latest() is None:
            with self.db:
                self.db.executemany("""INSERT INTO streams VALUES
                      (:stream,:device,:tag,:kind,:unit,:interval_s,:calculated)""",
                                    (asdict(s) for s in (STREAMS | CALCULATED).values()))
                self.db.execute("INSERT INTO runtime VALUES (1,:start,:start,:quick,0)",
                                {"start": start_ms, "quick": quick})
        self.start_ms, self.until_ms, self.quick, self.total = self.db.execute(
            "SELECT start_ms,until_ms,quick,total FROM runtime").fetchone()

        # Additive to version 1. One immutable series of quarter-hour closes per numeric field.
        self.db.execute("""CREATE TABLE IF NOT EXISTS b33_history(
            stream TEXT PRIMARY KEY, end_ms INTEGER, closes TEXT) WITHOUT ROWID""")
        self.seeded = self.has_field_history()
        # The first publishable close stays fixed even when replay starts on an older day.
        self.b33_after = (self.read_state() or {}).get("b33_after", self.start_ms)
        if self.db.execute("""SELECT 1 FROM checkpoint WHERE bar_type='TIME_15M'
                             AND json_type(state_json,'$.attention.momentum') IS NULL LIMIT 1""").fetchone():
            with self.transaction():
                self.begin_tick(self.until_ms)
                self.b33_after = self.until_ms
                self.db.execute("UPDATE states SET state_json=json_set(state_json,'$.b33_after',?)",
                                (self.b33_after,))
                self._upgrade_attention()

    def has_field_history(self):
        return self.db.execute("SELECT 1 FROM b33_history LIMIT 1").fetchone() is not None

    def seed_field_history(self, histories):
        """Save only the prefix before the first measured bar. Keep raw and Q17 counts intact."""
        end = self.start_ms - self.start_ms % FIFTEEN
        for stream, closes in histories:
            first = self.db.execute("""SELECT open_ts FROM bars
                WHERE stream=? AND bar_type='TIME_15M' ORDER BY close_ts LIMIT 1""", (stream,)).fetchone()
            overlap = max(0, (end - first[0]) // FIFTEEN) if first else 0
            if overlap:
                closes = closes[:-overlap]
            self.db.execute("INSERT INTO b33_history VALUES(?,?,?)",
                            (stream, end - overlap * FIFTEEN, encode(closes)))
        # A previously running worker must never notify for pre-upgrade bars on replay.
        self.b33_after = self.latest()
        self._upgrade_attention()

    def _upgrade_attention(self):
        """Restore pre-B33 or pre-seed snapshots without emitting historical events."""
        state = self.read_state() or {}
        needs_seed = not state.get("field_history") and self.has_field_history()
        targets = {r[0] for r in self.db.execute("""SELECT stream FROM checkpoint
            WHERE bar_type='TIME_15M' AND json_type(state_json,'$.attention.momentum') IS NULL""")}
        if needs_seed:
            targets.update(r[0] for r in self.db.execute("SELECT stream FROM b33_history"))
        for stream in sorted(targets):
            alarm = Attention()
            seed = self.db.execute("SELECT end_ms,closes FROM b33_history WHERE stream=?", (stream,)).fetchone()
            if seed:
                for close in json.loads(seed[1]):
                    alarm.step(close)
            rows = self.db.execute("""SELECT b.bar_id,b.close,r.outputs FROM bars b
                JOIN results r USING(bar_id) WHERE b.stream=? AND b.bar_type='TIME_15M'
                ORDER BY b.close_ts""", (stream,))
            for bar_id, close, payload in rows:
                outputs = json.loads(payload)
                flag = alarm.step(close)
                if "B33" not in outputs or outputs["B33"] is not flag:
                    outputs["B33"] = flag
                    self.db.execute("UPDATE results SET outputs=? WHERE bar_id=?", (encode(outputs), bar_id))
            saved = self.db.execute("""SELECT state_json FROM checkpoint
                WHERE stream=? AND bar_type='TIME_15M'""", (stream,)).fetchone()
            if saved:
                updated = json.loads(saved[0])
            else:
                updated = BetaState().save()
                updated["last_close_ts"] = seed[0]
            updated["attention"] = alarm.save()
            self.db.execute("INSERT OR REPLACE INTO checkpoint VALUES(?,'TIME_15M',?,?)",
                            (stream, updated["last_close_ts"], encode(updated)))
        if needs_seed:
            self.db.execute("""UPDATE states SET state_json=json_set(state_json,
                '$.field_history',1,'$.b33_after',?)""", (self.b33_after,))

    def transaction(self):
        return self.db

    def begin_tick(self, expected):
        self.db.execute("BEGIN IMMEDIATE")
        # Prewarming replaces checkpoints without advancing the clock.
        if self.latest() != expected or self.seeded != self.has_field_history():
            raise RuntimeError("Another worker changed the clock or field history. Close the extra worker and reopen the file.")

    def schedule(self, event, at_ms, duration_ms):
        self.db.execute("INSERT OR IGNORE INTO injections VALUES (:event,:at_ms,:duration_ms)",
                        {"event": event, "at_ms": at_ms, "duration_ms": duration_ms})

    def injections(self):
        return self.db.execute("SELECT event,at_ms,duration_ms FROM injections ORDER BY at_ms")

    def read_state(self):
        row = self.db.execute("SELECT state_json FROM states").fetchone()
        return json.loads(row[0]) if row else None

    def checkpoints(self):
        for name, kind, state in self.db.execute("SELECT stream,bar_type,state_json FROM checkpoint"):
            yield (name, kind), json.loads(state)

    def raw(self, start, end, meters=False):
        rows = self.db.execute("""SELECT r.stream,r.ts,r.value FROM readings r
            JOIN streams s ON s.stream=r.stream
            WHERE r.ts>=:start AND r.ts<:end AND s.calculated=0 AND (:meters=0 OR s.tag='Q')
            ORDER BY r.ts,r.stream""", {"start": start, "end": end, "meters": meters})
        for name, ts, val in rows:
            yield Reading(name, ts, _value(name, val))

    def replay_start(self, earliest):
        row = self.db.execute("SELECT max(ts) FROM snapshots WHERE ts<=:earliest",
                              {"earliest": earliest}).fetchone()
        return row[0] if row[0] is not None else self.start_ms

    def raw_count(self, start):
        return self.db.execute("""SELECT count(*) FROM readings WHERE ts>=:start AND stream IN
                               (SELECT stream FROM streams WHERE calculated=0)""",
                               {"start": start}).fetchone()[0]

    def changed(self, rows):
        return [r for r in rows if not self.db.execute(
            "SELECT 1 FROM readings WHERE ts=:ts AND stream=:stream AND value IS :value",
            {"stream": r.stream, "ts": r.ts, "value": r.value}).fetchone()]

    def append(self, rows):
        self.db.executemany("INSERT OR REPLACE INTO readings VALUES(:ts,:stream,:value)",
                            ({"stream": r.stream, "ts": r.ts, "value": r.value} for r in rows))

    def save(self, end, total, state, minutes, bars, outputs, checkpoints, events):
        self.db.executemany("""INSERT INTO minutes VALUES(
            :stream,:open_ts,:low,:high,:mean,:reading_count,:missing_count)""", (vars(b) for b in minutes))
        self.db.executemany("""INSERT INTO bars VALUES(:bar_id,:stream,:bar_type,:open_ts,:close_ts,
            :sequence,:open,:high,:low,:close,:mean,:reading_count,:missing_count,:quantity)""",
                            (dict(vars(b), bar_id=b.bar_id) for b in bars))
        self.db.executemany("INSERT INTO results VALUES(:bar_id,:outputs)",
                            ({"bar_id": k, "outputs": encode(v)} for k, v in outputs.items()))
        self.db.executemany("""INSERT OR REPLACE INTO checkpoint VALUES(
            :stream,:bar_type,:last_close_ts,:state_json)""", checkpoints)
        self.db.executemany("""INSERT INTO events VALUES(
            :ts,:rule,:device,:kind,:state,:previous,:value,:why)""", (asdict(e) for e in events))
        self.db.executemany("""INSERT INTO texts VALUES(:ts,:rule,'local_log')""",
                            ({"ts": e.ts, "rule": e.rule} for e in events if e.kind in ("notify", "signal_lost")))
        if self.has_field_history():
            state = dict(state, field_history=1)
        if self.b33_after > self.start_ms:
            state = dict(state, b33_after=self.b33_after)
        self.db.execute("INSERT OR REPLACE INTO states VALUES(1,:state)", {"state": encode(state)})
        self.db.execute("UPDATE runtime SET until_ms=:end, total=:total", {"end": end, "total": total})
        if end % DAY == 0:
            self._roll_day(end)

    def anchor(self, end):
        """Preserve the running estimates at a boundary where replay can begin."""
        states = [dict(r) for r in self.db.execute("SELECT * FROM checkpoint ORDER BY stream,bar_type")]
        self.db.execute("INSERT OR REPLACE INTO snapshots SELECT :ts,state_json,:checkpoints FROM states",
                        {"ts": end, "checkpoints": encode(states)})

    def _roll_day(self, end):
        """A midnight anchor lets corrections survive expiration of older raw rows."""
        self.anchor(end)
        self.db.execute("DELETE FROM snapshots WHERE ts<:ts", {"ts": end - 7 * DAY})
        self.db.execute("DELETE FROM readings WHERE ts<:ts", {"ts": end - 7 * DAY})
        self.db.execute("DELETE FROM minutes WHERE open_ts<:ts", {"ts": end - 90 * DAY})

    def warmup(self):
        count, earliest, streams = self.db.execute(
            "SELECT count(*),min(ts),count(DISTINCT stream) FROM readings WHERE ts<:start",
            {"start": self.start_ms}).fetchone()
        bars = self.db.execute("SELECT count(*) FROM bars WHERE bar_type='TIME_15M' AND close_ts<=:start",
                               {"start": self.start_ms}).fetchone()[0]
        return {"readings": count, "bars": bars, "streams": streams, "earliest": earliest}

    def writes(self):
        return self.db.total_changes

    def table_dump(self):
        """Small synthetic tests only. Include every stored table in a restart comparison."""
        return tuple(self.db.iterdump())

    def retained_start(self, until):
        return max(self.start_ms, until - until % DAY - 7 * DAY)

    def prior_attention_edges(self, start, end):
        """Edges already published before the upgrade, on the closed-bar clock."""
        return self.db.execute("""SELECT substr(rule,5),kind FROM events
            WHERE ts>? AND ts<=? AND rule GLOB 'B33/*' ORDER BY ts""", (start, min(end, self.b33_after)))

    def rewind(self, start):
        """Clear only replayable outputs. Retained raw samples remain the source of truth."""
        anchor = self.db.execute("SELECT state_json,checkpoints FROM snapshots WHERE ts=:ts", {"ts": start}).fetchone()
        if start > self.start_ms and not anchor:
            raise ValueError("No checkpoint remains for this correction.")
        args = {"start": start, "first": start - start % FIFTEEN, "minute": start - start % MINUTE}
        self.db.execute("DELETE FROM snapshots WHERE ts>:start", args)
        self.db.execute("DELETE FROM minutes WHERE open_ts>=:minute", args)
        self.db.execute("""DELETE FROM bars WHERE (bar_type='TIME_15M' AND open_ts>=:first)
                         OR (bar_type!='TIME_15M' AND close_ts>=:start)""", args)
        self.db.execute("DELETE FROM results WHERE bar_id NOT IN (SELECT bar_id FROM bars)")
        self.db.execute("""DELETE FROM readings WHERE ts>=:start AND stream IN
                           (SELECT stream FROM streams WHERE calculated=1)""", args)
        # Keep the anchor's closing edge and any pre-upgrade edges we cannot republish.
        self.db.execute("""DELETE FROM events WHERE ts>=:start
            AND (rule NOT GLOB 'B33/*' OR ts>:cut)""", dict(args, cut=max(start, self.b33_after)))
        self.db.execute("DELETE FROM texts WHERE ts>=:start", args)
        self.db.execute("DELETE FROM checkpoint")
        self.db.execute("DELETE FROM states")
        if anchor:
            self.db.execute("INSERT INTO states VALUES(1,:state)", {"state": anchor[0]})
            self.db.executemany("""INSERT INTO checkpoint VALUES(
                :stream,:bar_type,:last_close_ts,:state_json)""", json.loads(anchor[1]))
        self._upgrade_attention()

    def audit(self):
        """Recount every scheduled input, rebuild the bars, then recalculate with the batch library."""
        end = self.latest()
        start = self.retained_start(end)
        sizes = {name: spec.interval_s * 1000 for name, spec in STREAMS.items()}
        counts = {name: len(range(start + (-start % step), end, step)) for name, step in sizes.items()}
        expected = sum(counts.values())
        counted = duplicates = 0
        for stream, n, off_grid in self.db.execute("""
                SELECT r.stream,count(*),sum(r.ts%(1000*s.interval_s)!=0 OR r.ts<:start OR r.ts>=:end)
                FROM readings r JOIN streams s ON s.stream=r.stream WHERE s.calculated=0 AND r.ts>=:run_start GROUP BY r.stream""",
                                                  {"start": start, "end": end, "run_start": self.start_ms}):
            counted += n
            counts[stream] -= n - off_grid
            duplicates += off_grid
        # Exact duplicate keys cannot be committed. Report unexpected grid positions separately as excess.
        missing = sum(max(0, n) for n in counts.values())
        duplicates += sum(max(0, -n) for n in counts.values())
        warm = self.warmup()
        since = warm["earliest"] if warm["readings"] else start
        bad_bars = sum(1 for _ in self.db.execute(Q17, {
            "width": FIFTEEN, "start": since, "first": since - since % FIFTEEN, "end": end - end % FIFTEEN}))
        volume = {}
        anchor = self.db.execute("SELECT state_json FROM snapshots WHERE ts=:ts", {"ts": start}).fetchone()
        if anchor:
            volume = {k: VolumeBars().load(v) for k, v in json.loads(anchor[0])["volume"].items()}
        observed = {r["bar_id"]: dict(r) for r in self.db.execute(
            "SELECT * FROM bars WHERE bar_type!='TIME_15M' AND close_ts>=:ts", {"ts": start})}
        for r in self.raw(start, end, meters=True):
            if r.stream not in volume:
                volume[r.stream] = VolumeBars()
            for bar in volume[r.stream].step(r):
                bad_bars += observed.pop(bar.bar_id, None) != dict(vars(bar), bar_id=bar.bar_id)
        bad_bars += len(observed)
        rows = self.db.execute("""SELECT b.stream,b.bar_type,b.close,r.outputs,b.close_ts FROM bars b
               LEFT JOIN results r ON b.bar_id=r.bar_id ORDER BY b.stream,b.bar_type,b.close_ts,b.sequence""")
        checked = non_null = live_actual = bad = checked_bars = 0
        b33_checked = b33_known_live = b33_mismatches = 0
        field_known = set()
        for (stream, bar_type), history in groupby(rows, key=lambda r: (r[0], r[1])):
            group = list(history)
            checked_bars += len(group)
            seed = None
            if bar_type == "TIME_15M":
                seed = self.db.execute("SELECT closes FROM b33_history WHERE stream=?", (stream,)).fetchone()
            reference = batch_results([r[2] for r in group], time_bars=bar_type == "TIME_15M",
                                      attention_prefix=json.loads(seed[0]) if seed else ())
            for i, row in enumerate(group):
                got = json.loads(row[3]) if row[3] else {}
                for name, series in reference.items():
                    value = series[i]
                    checked += 1
                    known = not math.isnan(value)
                    live = row[4] > self.start_ms and known
                    non_null += int(known)
                    live_actual += int(live)
                    mismatch = (name not in got or known != (got[name] is not None)
                                or (known and abs(got[name] - value) > 1e-9))
                    bad += int(mismatch)
                    if name == "B33":
                        if live and seed:
                            field_known.add(stream)
                        b33_checked += 1
                        b33_known_live += int(live)
                        b33_mismatches += int(mismatch)
        orphaned = self.db.execute("SELECT count(*) FROM results WHERE bar_id NOT IN (SELECT bar_id FROM bars)").fetchone()[0]
        return {"expected": expected, "counted": counted, "missing": missing, "duplicates": duplicates,
                "bad_bars": bad_bars, "checked_bars": checked_bars, "bad_results": bad + orphaned,
                "checked_results": checked, "numeric_results": non_null, "live_numeric_results": live_actual,
                "b33_field_streams_known": len(field_known),
                "b33_checked": b33_checked, "b33_known_live": b33_known_live, "b33_mismatches": b33_mismatches,
                "warmup_readings": warm["readings"], "warmup_bars": warm["bars"], "events": self.events(),
                "ok": not (missing or duplicates or bad_bars or bad or orphaned)}

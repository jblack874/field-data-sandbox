"""Saved calculations, chart layouts and alarm acknowledgments, in one local SQLite file.

Revisions are only ever added. Editing makes a new one, restoring an old one makes a copy of it, and deleting
a calculation hides it without removing its history.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS calculations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL, updated TEXT NOT NULL, revision INTEGER NOT NULL, deleted INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS one_live_name ON calculations (name) WHERE deleted = 0;
CREATE TABLE IF NOT EXISTS revisions (
    calculation INTEGER NOT NULL REFERENCES calculations (id), revision INTEGER NOT NULL, source TEXT NOT NULL,
    params TEXT NOT NULL, note TEXT NOT NULL, valid INTEGER NOT NULL, sha256 TEXT NOT NULL, created TEXT NOT NULL,
    PRIMARY KEY (calculation, revision));
CREATE TABLE IF NOT EXISTS layouts (name TEXT PRIMARY KEY, body TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS acknowledgments (event TEXT PRIMARY KEY, calculation TEXT NOT NULL, acknowledged TEXT NOT NULL);
"""
VERSION = 1


class NameTaken(Exception):
    pass


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def fingerprint(source: str, params: dict[str, float]) -> str:
    return hashlib.sha256((source + "\n" + json.dumps(params, sort_keys=True)).encode()).hexdigest()


class Storage:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def open(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.row_factory = sqlite3.Row
            found = db.execute("PRAGMA user_version").fetchone()[0]
            if found > VERSION:
                raise RuntimeError(f"{self.path.name} was made by a newer version of the sandbox")
            if found < VERSION:
                db.executescript(SCHEMA)
                db.execute(f"PRAGMA user_version = {VERSION}")
            with db:
                yield db
        finally:
            db.close()

    # ------------------------------------------------------------ calculations

    def list(self) -> list[dict[str, Any]]:
        with self.open() as db:
            return [dict(r) for r in db.execute(
                "SELECT c.id, c.name, c.description, c.created, c.updated, c.revision, r.valid, r.source FROM calculations c "
                "JOIN revisions r ON r.calculation = c.id AND r.revision = c.revision WHERE c.deleted = 0 ORDER BY c.name COLLATE NOCASE")]

    def get(self, calc_id: int, revision: int | None = None) -> dict[str, Any] | None:
        with self.open() as db:
            row = db.execute(
                "SELECT c.id, c.name, c.description, c.updated, c.revision AS latest, r.revision, r.source, r.params, r.note, r.valid, r.sha256, r.created "
                "FROM calculations c JOIN revisions r ON r.calculation = c.id AND r.revision = COALESCE(?, c.revision) "
                "WHERE c.id = ? AND c.deleted = 0", (revision, calc_id)).fetchone()
        return dict(row) | {"params": json.loads(row["params"])} if row else None

    def saved_code(self, name: str) -> tuple[str, dict[str, float]] | None:
        """The current code and its saved limits, for calc(...)."""
        with self.open() as db:
            row = db.execute("SELECT r.source, r.params FROM calculations c JOIN revisions r ON r.calculation = c.id AND r.revision = c.revision "
                             "WHERE c.name = ? AND c.deleted = 0", (name,)).fetchone()
        return (row["source"], json.loads(row["params"])) if row else None

    def revisions(self, calc_id: int) -> list[dict[str, Any]]:
        with self.open() as db:
            return [dict(r) for r in db.execute(
                "SELECT revision, note, valid, sha256, created FROM revisions WHERE calculation = ? ORDER BY revision DESC", (calc_id,))]

    def create(self, name: str, description: str, source: str, params: dict[str, float], note: str, valid: bool) -> int:
        try:
            with self.open() as db:
                calc_id = db.execute("INSERT INTO calculations (name, description, created, updated, revision) VALUES (?, ?, ?, ?, 1)",
                                     (name, description, now(), now())).lastrowid
                self._add(db, calc_id, 1, source, params, note, valid)
        except sqlite3.IntegrityError:
            raise NameTaken(name) from None
        return calc_id

    def update(self, calc_id: int, name: str, description: str, source: str, params: dict[str, float], note: str, valid: bool) -> int | None:
        """Add a revision. Saving the same code and settings again adds nothing."""
        try:
            with self.open() as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT c.revision, r.sha256 FROM calculations c JOIN revisions r ON r.calculation = c.id AND r.revision = c.revision "
                                 "WHERE c.id = ? AND c.deleted = 0", (calc_id,)).fetchone()
                if row is None:
                    return None
                revision = row["revision"]
                if row["sha256"] != fingerprint(source, params):
                    revision += 1
                    self._add(db, calc_id, revision, source, params, note, valid)
                db.execute("UPDATE calculations SET name = ?, description = ?, updated = ?, revision = ? WHERE id = ?",
                           (name, description, now(), revision, calc_id))
        except sqlite3.IntegrityError:
            raise NameTaken(name) from None
        return revision

    @staticmethod
    def _add(db: sqlite3.Connection, calc_id: int, revision: int, source: str, params: dict[str, float], note: str, valid: bool) -> None:
        db.execute("INSERT INTO revisions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (calc_id, revision, source, json.dumps(params), note, int(valid), fingerprint(source, params), now()))

    def delete(self, calc_id: int) -> bool:
        with self.open() as db:
            return db.execute("UPDATE calculations SET deleted = 1, updated = ? WHERE id = ? AND deleted = 0", (now(), calc_id)).rowcount > 0

    # ------------------------------------------------------------ layouts and alarms

    def layouts(self) -> list[dict[str, Any]]:
        with self.open() as db:
            return [{"name": r["name"], "updated": r["updated"], "body": json.loads(r["body"])}
                    for r in db.execute("SELECT * FROM layouts ORDER BY name COLLATE NOCASE")]

    def save_layout(self, name: str, body: dict[str, Any]) -> None:
        with self.open() as db:
            db.execute("INSERT INTO layouts VALUES (?, ?, ?) ON CONFLICT (name) DO UPDATE SET body = excluded.body, updated = excluded.updated",
                       (name, json.dumps(body), now()))

    def delete_layout(self, name: str) -> bool:
        with self.open() as db:
            return db.execute("DELETE FROM layouts WHERE name = ?", (name,)).rowcount > 0

    def acknowledge(self, event: str, calculation: str) -> str:
        with self.open() as db:
            db.execute("INSERT OR IGNORE INTO acknowledgments VALUES (?, ?, ?)", (event, calculation, now()))
            return db.execute("SELECT acknowledged FROM acknowledgments WHERE event = ?", (event,)).fetchone()[0]

    def acknowledged(self) -> dict[str, str]:
        with self.open() as db:
            return {r["event"]: r["acknowledged"] for r in db.execute("SELECT event, acknowledged FROM acknowledgments")}

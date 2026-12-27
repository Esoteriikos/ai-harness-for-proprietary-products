"""Saved progress and the record of accepted changes, in one SQLite file."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS session (
  id TEXT PRIMARY KEY, document TEXT NOT NULL, draft TEXT NOT NULL, request TEXT NOT NULL, status TEXT NOT NULL,
  base TEXT NOT NULL, state TEXT NOT NULL DEFAULT '{}', created REAL NOT NULL, changed REAL NOT NULL);
CREATE TABLE IF NOT EXISTS step (
  session TEXT NOT NULL REFERENCES session(id), n INTEGER NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL,
  draft TEXT, at REAL NOT NULL, PRIMARY KEY (session, n));
CREATE TABLE IF NOT EXISTS accepted (
  id TEXT PRIMARY KEY, session TEXT NOT NULL, document TEXT NOT NULL, before TEXT NOT NULL, after TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('writing', 'done', 'undoing', 'undone', 'unsure')), at REAL NOT NULL);
"""


class Store:
    def __init__(self, path: Path | str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, timeout=10)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        self._db.close()

    def start(self, document: str, draft: str, request: str, base: str) -> str:
        key, now = uuid.uuid4().hex[:12], time.time()
        with self._db:
            self._db.execute(
                "INSERT INTO session (id, document, draft, request, status, base, created, changed) VALUES (?,?,?,?,?,?,?,?)",
                (key, document, draft, request, "working", base, now, now),
            )
        return key

    def session(self, key: str) -> dict[str, Any] | None:
        row = self._db.execute("SELECT * FROM session WHERE id = ?", (key,)).fetchone()
        return {**dict(row), "state": json.loads(row["state"])} if row else None

    def sessions(self, status: str | None = None) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT id FROM session WHERE ? IS NULL OR status = ? ORDER BY created DESC", (status, status)
        )
        return [s for r in rows if (s := self.session(r["id"]))]

    def update(self, key: str, **values: Any) -> None:
        if "state" in values:
            values["state"] = json.dumps(values["state"], ensure_ascii=False)
        values["changed"] = time.time()
        with self._db:
            self._db.execute(
                f"UPDATE session SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?", (*values.values(), key)
            )

    def step(self, key: str, kind: str, data: Any, draft: str | None = None) -> None:
        """Adds one step. `draft` is the saved text of the draft after it, so that work can go on from there."""
        with self._db:
            self._db.execute(
                "INSERT INTO step SELECT ?, COALESCE(MAX(n), 0) + 1, ?, ?, ?, ? FROM step WHERE session = ?",
                (key, kind, json.dumps(data, ensure_ascii=False), draft, time.time(), key),
            )

    def steps(self, key: str) -> list[dict[str, Any]]:
        rows = self._db.execute("SELECT * FROM step WHERE session = ? ORDER BY n", (key,))
        return [{**dict(r), "data": json.loads(r["data"])} for r in rows]

    def last_draft(self, key: str) -> str | None:
        row = self._db.execute(
            "SELECT draft FROM step WHERE session = ? AND draft IS NOT NULL ORDER BY n DESC LIMIT 1", (key,)
        ).fetchone()
        return row["draft"] if row else None

    def accept(self, session: str, document: str, before: str, after: str) -> str:
        key = uuid.uuid4().hex[:12]
        with self._db:
            self._db.execute(
                "INSERT INTO accepted VALUES (?,?,?,?,?,'writing',?)",
                (key, session, document, before, after, time.time()),
            )
        return key

    def mark(self, accepted: str, status: str) -> None:
        with self._db:
            self._db.execute("UPDATE accepted SET status = ? WHERE id = ?", (status, accepted))

    def accepted(self, document: str | None = None) -> list[dict[str, Any]]:
        """Accepted changes, newest first."""
        rows = self._db.execute(
            "SELECT * FROM accepted WHERE ? IS NULL OR document = ? ORDER BY at DESC, rowid DESC", (document, document)
        )
        return [dict(r) for r in rows]

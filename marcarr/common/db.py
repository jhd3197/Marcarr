"""SQLite: one shared connection behind a lock, WAL, a tiny migration runner.

Statements autocommit; wrap several in transaction() to make them one unit.

An app passes its migrations: a list where step i (1-based) brings the database from
user_version i-1 to i. A step is SQL text or a function returning it. Never edit a
released step; append a new one."""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import threading
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

Migration = str | Callable[[], str]


class Database:
    def __init__(self, path: Path | str, migrations: Sequence[Migration] = ()):
        self.path = str(path)
        self.migrations = list(migrations)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._depth = 0  # nesting of transaction() on the thread holding the lock
        # isolation_level=None: no implicit transactions; transaction() opens them
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")  # safe with WAL, far fewer fsyncs
        self._conn.execute("PRAGMA busy_timeout=5000")  # another process (the CLI) may write
        self._migrate()
        self._conn.execute("PRAGMA foreign_keys=ON")

    def _migrate(self) -> None:
        """Run pending migrations, each in one transaction with its user_version
        bump: a step that fails leaves the database as it was, not half-built."""
        with self._lock:
            have = self._conn.execute("PRAGMA user_version").fetchone()[0]
            if have > len(self.migrations):
                log.warning("%s is at schema version %s, newer than this program knows (%s)",
                            self.path, have, len(self.migrations))
            for i, step in enumerate(self.migrations[have:], start=have + 1):
                sql = step() if callable(step) else step
                try:
                    self._conn.executescript(
                        f"BEGIN;\n{sql}\nPRAGMA user_version = {i};\nCOMMIT;")
                except sqlite3.Error:
                    if self._conn.in_transaction:
                        self._conn.execute("ROLLBACK")
                    raise

    @contextlib.contextmanager
    def transaction(self) -> Iterator[None]:
        """Group writes: all of them land, or none (nested calls join the outer one)."""
        with self._lock:
            outer = self._depth == 0
            if outer:
                self._conn.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield
            except BaseException:
                self._depth -= 1
                if outer:
                    self._conn.execute("ROLLBACK")
                raise
            self._depth -= 1
            if outer:
                self._conn.execute("COMMIT")

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        """Run one statement; returns the rows it changed (sqlite3's rowcount: -1
        for statements that change none, like CREATE or PRAGMA)."""
        with self._lock:
            return self._conn.execute(sql, tuple(params)).rowcount

    @property
    def version(self) -> int:
        """The schema version (PRAGMA user_version) the database is at."""
        with self._lock:
            return int(self._conn.execute("PRAGMA user_version").fetchone()[0])

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, tuple(params)).fetchall()

    def one(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"))

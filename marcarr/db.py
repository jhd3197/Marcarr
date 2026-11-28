"""Marcarr's database: the shared SQLite wrapper (marcarr.common.db) with Marcarr's
schema (schema.py) and its housekeeping."""

from __future__ import annotations

import datetime as _dt
import time
from pathlib import Path

from .common.db import Database as _Database
from .common.db import Migration, dumps  # noqa: F401 - re-exported for old imports
from .schema import MIGRATIONS


class Database(_Database):
    def __init__(self, path: Path | str):
        super().__init__(path, MIGRATIONS)

    def prune(self, jobs_days: int = 30, http_days: int = 60) -> dict[str, int]:
        """Drop finished jobs and catalogue replies past their use, then let SQLite
        refresh its query statistics."""
        jobs_cut = (_dt.datetime.now() - _dt.timedelta(days=jobs_days)).isoformat(
            timespec="seconds")
        with self._lock:
            jobs = self._conn.execute(
                "DELETE FROM jobs WHERE status IN ('done','failed','cancelled')"
                " AND updated_at < ?", (jobs_cut,)).rowcount
            self._conn.execute("DELETE FROM webhook_calls WHERE at < ?", (jobs_cut,))
            http = self._conn.execute("DELETE FROM http_cache WHERE fetched_at < ?",
                                      (time.time() - http_days * 86400,)).rowcount
            self._conn.execute("PRAGMA optimize")
        return {"jobs": jobs, "http_cache": http}

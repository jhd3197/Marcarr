"""Marcarr's job queue: the shared one (marcarr.common.jobs) with Marcarr's lanes.

"heavy" is analysis the person (or on_new / Analyse left) queued, as many at once as
Settings allows. "backfill" is catch-up for modules an app turned on: its own cap,
never in front of a heavy job. "light" is library scans, labels, downloads and the
backfill dispatcher, one at a time. Two jobs on one video never run together: the
second may need the first's results (faces need scenes), and both write the same steps.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .common.db import Database
from .common.jobs import (  # noqa: F401 - re-exported for old imports
    ACTIVE,
    JOBS_TABLE,
    Finished,
    Handler,
    JobContext,
)
from .common.jobs import JobStore as _JobStore
from .common.jobs import Worker as _Worker

HEAVY = frozenset({"analyse", "compare"})
LANES = ("heavy", "light")


def lane_of(kind: str) -> str:
    return "heavy" if kind in HEAVY else "light"


class JobStore(_JobStore):
    def __init__(self, db: Database):
        super().__init__(db, lanes=dict.fromkeys(HEAVY, "heavy"), exclusive="video")

    def queued_analyse(self, vid: str) -> dict[str, Any] | None:
        """The queued analyse job for this video, if any (any lane)."""
        for r in self.db.query(
            "SELECT * FROM jobs WHERE status = 'queued' AND kind = 'analyse' ORDER BY created_at, rowid"
        ):
            job = self._row(r)
            if job["payload"].get("video") == vid:
                return job
        return None


class Worker(_Worker):
    def __init__(
        self,
        store: _JobStore,
        handlers: Mapping[str, Handler],
        on_finish: Finished | None = None,
        heavy_threads: int = 1,
        backfill_threads: int = 1,
        **kw: Any,
    ):
        # A third lane, "backfill", runs catch-up analyses so they never sit in
        # front of a film the person queued (heavy). Default includes it; a test
        # that passes threads= keeps full control.
        if kw.get("threads") is None:
            kw["threads"] = {
                "light": 1,
                "heavy": max(1, int(heavy_threads)),
                "backfill": max(1, int(backfill_threads)),
            }
        kw.setdefault("pausable", ("heavy", "backfill"))
        kw.setdefault("name", "marcarr-worker")
        super().__init__(store, handlers, on_finish, heavy_threads, **kw)

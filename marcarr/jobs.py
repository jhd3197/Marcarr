"""Marcarr's job queue: the shared one (marcarr.common.jobs) with Marcarr's lanes.

"heavy" is analysis (as many at once as Settings allows), "light" is library scans,
labels and downloads, one at a time. Two jobs on one video never run together: the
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


class Worker(_Worker):
    def __init__(self, store: _JobStore, handlers: Mapping[str, Handler],
                 on_finish: Finished | None = None, heavy_threads: int = 1, **kw: Any):
        kw.setdefault("name", "marcarr-worker")
        super().__init__(store, handlers, on_finish, heavy_threads, **kw)

"""Marcarr's job queue: analysis on the heavy lane, one job per video at a time."""

from __future__ import annotations

import pytest

from marcarr.common.errors import NotFoundError
from marcarr.db import Database
from marcarr.jobs import HEAVY, JobStore, Worker, lane_of


@pytest.fixture()
def store(tmp_path) -> JobStore:
    db = Database(tmp_path / "m.db")
    yield JobStore(db)
    db.close()


def test_lanes(store) -> None:
    assert {"analyse", "compare"} == HEAVY
    for kind in ("analyse", "compare"):
        assert lane_of(kind) == store.lane_of(kind) == "heavy"
    for kind in ("scan", "labels", "faces_models"):
        assert lane_of(kind) == store.lane_of(kind) == "light"
    assert store.add("analyse", "A", {"video": "v1"})["lane"] == "heavy"
    assert store.add("scan", "Scan", {})["lane"] == "light"


def test_next_queued_by_lane_and_order(store) -> None:
    a = store.add("analyse", "A", {"video": "v1"})
    s = store.add("scan", "Scan", {})
    b = store.add("analyse", "B", {"video": "v2"})
    assert store.next_queued("heavy")["id"] == a["id"]
    assert store.next_queued("light")["id"] == s["id"]
    store.update(a["id"], status="running")
    assert store.next_queued("heavy")["id"] == b["id"]
    assert store.depth() == {"queued": 2, "running": 1}


def test_two_jobs_on_one_video_never_run_together(store) -> None:
    a = store.add("analyse", "A", {"video": "v1"})
    store.add("compare", "A again", {"video": "v1"})
    other = store.add("analyse", "B", {"video": "v2"})
    store.update(a["id"], status="running")
    assert store.next_queued("heavy")["id"] == other["id"]  # v1 is busy; v2 is not
    store.update(other["id"], status="running")
    assert store.next_queued("heavy") is None
    store.update(a["id"], status="done")
    assert store.next_queued("heavy")["title"] == "A again"


def test_after_waits_for_the_other_job(store) -> None:
    first = store.add("scan", "Scan", {})
    then = store.add("labels", "Labels", {"after": first["id"]})
    store.update(first["id"], status="running")
    assert store.next_queued("light") is None
    store.update(first["id"], status="failed")
    assert store.next_queued("light")["id"] == then["id"]


def test_requeue_find_and_delete(store) -> None:
    a = store.add("analyse", "A", {"video": "v1"})
    assert store.find_queued("analyse", "A", {"video": "v1"})["id"] == a["id"]
    store.update(a["id"], status="running")
    assert store.requeue_running() == 1 and store.get(a["id"])["status"] == "queued"
    with pytest.raises(ValueError, match="cancel"):
        store.delete(a["id"])  # a queued or running job is cancelled first
    store.update(a["id"], status="done")
    store.delete(a["id"])
    with pytest.raises(NotFoundError):
        store.get(a["id"])


def test_worker_runs_handlers_and_reports(store) -> None:
    seen: list[tuple[str, str]] = []
    finished: list[str] = []

    def analyse(payload, ctx):
        ctx.progress(0.5, "half")
        seen.append(("analyse", payload["video"]))
        return {"ok": True}

    def boom(payload, ctx):
        raise RuntimeError("no luck")

    w = Worker(
        store,
        {"analyse": analyse, "scan": boom},
        on_finish=lambda job: finished.append(job["status"]),
        heavy_threads=2,
    )
    assert w.heavy_threads == 2
    ok = w.submit("analyse", "A", {"video": "v1"})
    bad = w.submit("scan", "Scan", {})
    assert w.run_pending() == 2
    assert seen == [("analyse", "v1")]
    assert store.get(ok["id"])["status"] == "done"
    assert store.get(ok["id"])["result"] == {"ok": True}
    failed = store.get(bad["id"])
    assert failed["status"] == "failed" and failed["message"] == "no luck"
    assert sorted(finished) == ["done", "failed"]


def test_analyse_can_run_on_the_backfill_lane(store) -> None:
    job = store.add("analyse", "Catch-up", {"video": "v1", "backfill": True}, lane="backfill")
    assert job["lane"] == "backfill"
    assert store.next_queued("heavy") is None
    assert store.next_queued("backfill")["id"] == job["id"]
    # a user job for another video is picked on heavy while this one is queued
    user = store.add("analyse", "Mine", {"video": "v2"})
    assert user["lane"] == "heavy"
    assert store.next_queued("heavy")["id"] == user["id"]
    # the same video: exclusive holds the user job until the backfill running one finishes
    store.update(job["id"], status="running")
    later = store.add("analyse", "Mine too", {"video": "v1"})
    assert store.next_queued("heavy")["id"] == user["id"]  # v2 is free; v1 is busy
    store.update(job["id"], status="done")
    store.update(user["id"], status="running")  # only `later` is left on heavy
    # skip a blocked backfill lane when picking across lanes
    other = store.add("analyse", "More", {"video": "v3", "backfill": True}, lane="backfill")
    assert store.next_queued(skip_lanes=["backfill"])["id"] == later["id"]
    assert store.next_queued(skip_lanes=["heavy", "backfill"]) is None
    assert other["lane"] == "backfill"

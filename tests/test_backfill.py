"""Catch-up throttle: its own lane, never in front of a user job, pause, quiet hours,
and low OS priority for ffmpeg."""

from __future__ import annotations

import datetime as _dt
import os
import subprocess
import sys

import pytest

from marcarr import proc
from marcarr.config import in_daily_window, parse_clock


@pytest.fixture()
def lib(core):
    vids = []
    for i in (1, 2, 3):
        tid = f"movie:tmdb:{i}"
        core.store.upsert_title(
            {
                "id": tid,
                "type": "movie",
                "name": f"Film {i}",
                "sort_name": f"film {i}",
                "year": 2020,
                "tmdb_id": i,
            }
        )
        vids.append(
            core.store.upsert_video(
                tid, f"/media/film{i}.mkv", {"content_key": f"k{i}", "size": i, "duration": 60}, ""
            )
        )
    return vids


def _register(client, needs=("scenes",)):
    r = client.post("/api/v1/apps/register", json={"name": "doblarr", "needs": list(needs)})
    assert r.status_code == 200, r.text
    return r.json()


def _analyse(core, status: str = "queued"):
    return [j for j in core.jobs.list(500, status=status) if j["kind"] == "analyse"]


def test_parse_clock_and_daily_window() -> None:
    assert parse_clock("1:00") == _dt.time(1, 0)
    assert parse_clock("01:00:30") == _dt.time(1, 0, 30)
    with pytest.raises(ValueError, match="HH:MM"):
        parse_clock("25:00")
    noon = _dt.datetime(2026, 1, 1, 12, 0)
    assert in_daily_window("", "", noon) is True
    assert in_daily_window("01:00", "07:00", noon) is False
    assert in_daily_window("01:00", "07:00", _dt.datetime(2026, 1, 1, 3, 0)) is True
    assert in_daily_window("01:00", "07:00", _dt.datetime(2026, 1, 1, 7, 0)) is False  # end exclusive
    # overnight
    assert in_daily_window("22:00", "07:00", _dt.datetime(2026, 1, 1, 23, 0)) is True
    assert in_daily_window("22:00", "07:00", _dt.datetime(2026, 1, 1, 6, 59)) is True
    assert in_daily_window("22:00", "07:00", _dt.datetime(2026, 1, 1, 8, 0)) is False
    assert in_daily_window("08:00", "08:00", noon) is True  # a 24-hour window


def test_backfill_analyses_use_their_own_lane(client, core, lib) -> None:
    _register(client, ["scenes"])
    core.worker.run_pending("light")
    jobs = _analyse(core)
    assert len(jobs) == 3 and all(j["lane"] == "backfill" and j["payload"]["backfill"] for j in jobs)
    assert core.worker.threads["backfill"] == 1
    # a film the person starts goes on heavy and is picked first, even if it was queued later
    user = core.pipeline.submit(lib[0])
    assert user["job"]  # promoted the existing catch-up job
    promoted = core.jobs.get(user["job"])
    assert promoted["lane"] == "heavy" and "backfill" not in promoted["payload"]
    # the other two stay on the backfill lane
    left = [j for j in _analyse(core) if j["id"] != promoted["id"]]
    assert all(j["lane"] == "backfill" for j in left)
    # picking across lanes skips backfill when it is blocked, so the user job still runs
    paused = core.modules.set_paused(True)
    assert paused["paused"] is True
    assert core.worker.run_pending() == 1  # only the heavy one
    assert (
        core.jobs.get(promoted["id"])["status"] == "done"
        or core.jobs.get(promoted["id"])["status"] == "failed"
    )
    assert all(core.jobs.get(j["id"])["status"] == "queued" for j in left)
    core.modules.set_paused(False)
    assert core.worker.run_pending("backfill") == 2


def test_a_new_user_job_is_not_stuck_behind_catch_up(core, lib) -> None:
    for vid in lib:
        core.pipeline.submit(vid, ["shots"], backfill=True)
    assert [j["lane"] for j in _analyse(core)] == ["backfill", "backfill", "backfill"]
    # a different video the person starts now
    core.store.upsert_title(
        {
            "id": "movie:tmdb:9",
            "type": "movie",
            "name": "Mine",
            "sort_name": "mine",
            "year": 2020,
            "tmdb_id": 9,
        }
    )
    mine = core.store.upsert_video(
        "movie:tmdb:9", "/media/mine.mkv", {"content_key": "k9", "size": 9, "duration": 60}, ""
    )
    user = core.pipeline.submit(mine, ["shots"])
    assert core.jobs.get(user["job"])["lane"] == "heavy"
    picked = core.jobs.next_queued("heavy")
    assert picked["id"] == user["job"]
    assert core.jobs.next_queued("backfill")["payload"]["video"] == lib[0]


def test_pause_and_resume_via_the_api(client, core, lib) -> None:
    _register(client, ["scenes"])
    core.worker.run_pending("light")
    status = client.get("/api/v1/backfill").json()
    assert status["open"] is True
    paused = client.post("/api/v1/backfill/pause").json()
    assert paused["paused"] is True and paused["open"] is False
    assert core.worker.run_pending("backfill") == 0
    assert _analyse(core)  # still queued
    # an app key may read the status, not pause or resume
    h = {"X-Api-Key": core.keys.add("app", ["read", "propose", "run"])["key"]}
    seen = client.get("/api/v1/backfill", headers=h)
    assert seen.status_code == 200
    denied = client.post("/api/v1/backfill/pause", headers=h)
    assert denied.status_code == 403
    denied = client.post("/api/v1/backfill/resume", headers=h)
    assert denied.status_code == 403
    resumed = client.post("/api/v1/backfill/resume")
    assert resumed.json()["open"] is True
    assert core.worker.run_pending("backfill") == 3


def test_quiet_hours_hold_new_catch_up(client, core, lib, monkeypatch) -> None:
    class Noon(_dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 6, 1, 12, 0)

    monkeypatch.setattr("marcarr.config._dt.datetime", Noon)
    new = core.cfg.model_copy(deep=True)
    new.apps.backfill_window_start = "01:00"
    new.apps.backfill_window_end = "02:00"
    core.save_config(new)
    closed, heavy = core.modules.backfill_open("backfill"), core.modules.backfill_open("heavy")
    assert closed is False and heavy is True
    _register(client, ["scenes"])
    core.worker.run_pending("light")  # the dispatcher still queues
    assert _analyse(core)
    st = client.get("/api/v1/backfill").json()
    assert st["in_window"] is False and st["open"] is False and st["paused"] is False
    assert st["window_start"] == "01:00" and st["queued"] == 3
    assert core.worker.run_pending("backfill") == 0
    # opening the window (or clearing it) lets them start
    new = core.cfg.model_copy(deep=True)
    new.apps.backfill_window_start = ""
    new.apps.backfill_window_end = ""
    core.save_config(new)
    opened = core.modules.backfill_open("backfill")
    assert opened is True
    assert core.worker.run_pending("backfill") == 3


def test_backfill_at_once_is_applied_when_settings_are_saved(client, core) -> None:
    assert core.worker.threads["backfill"] == 1
    r = client.put("/api/v1/settings", json={"apps": {**core.cfg.apps.model_dump(), "backfill_at_once": 2}})
    assert r.status_code == 200, r.text
    assert core.cfg.apps.backfill_at_once == 2
    assert core.worker.threads["backfill"] == 2
    assert r.json()["apps"]["backfill_low_priority"] is True
    bad = client.put(
        "/api/v1/settings", json={"apps": {**core.cfg.apps.model_dump(), "backfill_window_start": "25:00"}}
    )
    assert bad.status_code == 400


def test_low_priority_kwargs_and_a_child_process() -> None:
    assert proc.kwargs() == {}
    with proc.prefer_low(False):
        assert proc.kwargs() == {}
    with proc.prefer_low():
        extra = proc.kwargs()
        if sys.platform == "win32":
            assert extra["creationflags"] & proc.BELOW_NORMAL_PRIORITY_CLASS
        else:
            assert callable(extra["preexec_fn"])
            # the wrapper actually nicens a child
            proc.install()
            out = subprocess.run(
                [sys.executable, "-c", "import os; print(os.nice(0))"],
                capture_output=True,
                text=True,
                check=True,
            )
            # this process is typically nice 0; the child should be 10 higher, capped at 19
            got = int(out.stdout.strip())
            assert got >= min(10, 19)
    # the flag does not leak
    assert proc.kwargs() == {}
    if sys.platform != "win32":
        out = subprocess.run(
            [sys.executable, "-c", "import os; print(os.nice(0))"], capture_output=True, text=True, check=True
        )
        assert int(out.stdout.strip()) == os.nice(0)

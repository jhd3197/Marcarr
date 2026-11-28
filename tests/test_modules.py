"""Module enablement from registered apps: free modules turn on and backfill, costly
ones (tags) wait for the person, the AI limit pauses a backfill, Settings can force a
module off, and a stale app stops new work."""

from __future__ import annotations

import datetime as _dt
import threading
import time

import pytest

from marcarr import apps as appsmod
from marcarr import states as stmod
from marcarr.client import MarcarrClient, register_app


@pytest.fixture()
def lib(core):
    """Two current videos that were never analysed; AI has a model but is off."""
    vids = []
    for i in (1, 2):
        tid = f"movie:tmdb:{i}"
        core.store.upsert_title({"id": tid, "type": "movie", "name": f"Film {i}",
                                 "sort_name": f"film {i}", "year": 2020, "tmdb_id": i})
        vids.append(core.store.upsert_video(tid, f"/media/film{i}.mkv",
                                            {"content_key": f"k{i}", "size": i, "duration": 60}, ""))
    _cfg(core, ai={"enabled": False, "model": "openai/gpt-4o-mini", "monthly_limit": 10.0})
    return vids


def _cfg(core, **sections) -> None:
    new = core.cfg.model_copy(deep=True)
    for sec, vals in sections.items():
        part = getattr(new, sec)
        setattr(new, sec, type(part).model_validate({**part.model_dump(), **vals}))
    core.save_config(new)


def _jobs(core, kind: str, status: str = "queued") -> list[dict]:
    return [j for j in core.jobs.list(500, status=status) if j["kind"] == kind]


def _register(client, name="doblarr", needs=("scenes",), **kw):
    r = client.post("/api/v1/apps/register", json={"name": name, "needs": list(needs), **kw})
    assert r.status_code == 200, r.text
    return r.json()


def _mod(client, m: str) -> dict:
    return next(x for x in client.get("/api/v1/modules").json() if x["module"] == m)


def test_a_free_need_turns_on_and_backfills_without_a_restart(client, core, lib) -> None:
    reply = _register(client, needs=["scenes"])
    assert reply["modules"]["scenes"]["enabled"] is True
    [bf] = _jobs(core, "backfill")
    assert bf["payload"] == {"modules": ["scenes"]}
    core.worker.run_pending("light")
    analyses = _jobs(core, "analyse")
    assert len(analyses) == 2
    steps = analyses[0]["payload"]["steps"]
    assert {"shots", "subtitles", "scenes"} <= set(steps) and "tags" not in steps
    # the heartbeat with the same needs queues nothing more
    _register(client, needs=["scenes"])
    assert _jobs(core, "backfill") == []
    # a new need does, at once
    _register(client, needs=["scenes", "cast"])
    assert [j["payload"]["modules"] for j in _jobs(core, "backfill")] == [["cast"]]


def test_tags_wait_for_the_person(client, core, lib) -> None:
    reply = _register(client, "fanscut", needs=["tags"])
    assert reply["modules"]["tags"]["enabled"] is False
    assert reply["modules"]["tags"]["state"] == "needs_approval"
    m = _mod(client, "tags")
    assert m["waiting_for_approval"] == ["fanscut"] and m["on"] is False
    assert "Requested by fanscut" in m["detail"]
    assert "tags" not in core.caps().granted and _jobs(core, "backfill") == []
    info = stmod.step_info({}, core.cfg, core.caps())
    assert info["tags"]["state"] == "off"

    r = client.post("/api/v1/modules/tags/approve", json={"app": "fanscut"})
    assert r.status_code == 200 and r.json()["state"] == "on", r.text
    assert core.cfg.apps.approved == {"tags": ["fanscut"]}
    assert "tags" in core.caps().granted
    assert stmod.step_info({}, core.cfg, core.caps())["tags"]["state"] == "notrun"
    assert [j["payload"]["modules"] for j in _jobs(core, "backfill")] == [["tags"]]
    core.worker.run_pending("light")
    assert all("tags" in j["payload"]["steps"] for j in _jobs(core, "analyse"))

    # another app asking for tags needs its own click
    other = _register(client, "lister", needs=["tags"])
    assert other["modules"]["tags"]["enabled"] is True  # tags are on (for fanscut)...
    assert _mod(client, "tags")["waiting_for_approval"] == ["lister"]  # ...lister still asks

    client.post("/api/v1/modules/tags/revoke", json={"app": "fanscut"})
    assert core.cfg.apps.approved == {}
    assert _mod(client, "tags")["state"] == "needs_approval"


def test_auto_approve_costly(client, core, lib) -> None:
    r = client.put("/api/v1/settings", json={"apps": {"auto_approve_costly": True}})
    assert r.status_code == 200, r.text
    reply = _register(client, "fanscut", needs=["tags"])
    assert reply["modules"]["tags"]["enabled"] is True
    assert [j["payload"]["modules"] for j in _jobs(core, "backfill")] == [["tags"]]


def test_only_the_person_approves(client, core, lib) -> None:
    _register(client, "fanscut", needs=["tags"])
    every = {"X-Api-Key": core.keys.add("fc", ["read", "propose", "review", "run",
                                               "apps:register"])["key"]}
    r = client.post("/api/v1/modules/tags/approve", headers=every, json={"app": "fanscut"})
    assert r.status_code == 403
    assert client.put("/api/v1/settings", headers=every,
                      json={"apps": {"auto_approve_costly": True}}).status_code == 403
    assert client.get("/api/v1/modules", headers=every).status_code == 200
    assert client.post("/api/v1/modules/scenes/approve", json={"app": "fanscut"}).status_code == 400
    assert client.post("/api/v1/modules/tags/approve", json={"app": "nobody"}).status_code == 404
    assert client.post("/api/v1/modules/wat/approve", json={"app": "fanscut"}).status_code == 404
    assert core.cfg.apps.approved == {}


def test_settings_can_force_a_module_off(client, core, lib) -> None:
    steps = {**core.cfg.analysis.steps, "tags": False, "faces": False}
    _cfg(core, analysis={"steps": steps}, faces={"enabled": False},
         apps={"auto_approve_costly": True})
    reply = _register(client, "fanscut", needs=["tags", "faces"])
    assert reply["modules"]["tags"]["state"] == "forced_off"
    assert reply["modules"]["faces"]["enabled"] is False
    assert core.caps().granted == frozenset()
    assert _jobs(core, "backfill") == []
    # faces off in Settings (not forced) does turn on for an app
    _cfg(core, analysis={"steps": {**steps, "faces": True}})
    assert "faces" in core.caps().granted
    assert _mod(client, "faces")["on"] is True


def test_backfills_keep_to_the_ai_limit(client, core, lib) -> None:
    _cfg(core, apps={"auto_approve_costly": True}, ai={"monthly_limit": 1.0})
    core.store.add_usage(None, "tags", 1.5, 100)
    _register(client, "fanscut", needs=["scenes", "tags"])
    core.worker.run_pending("light")
    [bf] = _jobs(core, "backfill", "done")
    assert bf["result"]["paused"] == ["tags"]
    assert all("tags" not in j["payload"]["steps"] for j in _jobs(core, "analyse"))
    m = _mod(client, "tags")
    assert m["backfill"] == "paused" and "limit is reached" in m["detail"]
    # more room (a new month, or a higher limit): the next sync picks it up again
    _cfg(core, ai={"monthly_limit": 5.0})
    assert [j["payload"]["modules"] for j in _jobs(core, "backfill")] == [["tags"]]
    core.worker.run_pending("light")
    assert core.store.kv("apps.backfill_paused") == []


def test_the_tags_step_pauses_the_backfill_at_the_limit(core, lib) -> None:
    from marcarr.common.errors import MarcarrError

    _cfg(core, apps={"auto_approve_costly": True}, ai={"monthly_limit": 1.0})
    core.apps.register({"name": "fanscut", "needs": ["tags"]}, admin=True)
    core.store.add_usage(None, "tags", 2.0, 10)
    with pytest.raises(MarcarrError, match="limit"):
        core.pipeline.step_tags(lib[0], lambda *a: None, None)
    assert core.store.kv("apps.backfill_paused") == ["tags"]


def test_a_stale_app_stops_new_work(client, core, lib) -> None:
    _cfg(core, apps={"auto_approve_costly": True})
    _register(client, "fanscut", needs=["tags"])
    old = (_dt.datetime.now() - appsmod.STALE_AFTER - _dt.timedelta(hours=1)).isoformat()
    core.db.execute("UPDATE apps SET last_seen = ?", (old,))
    core.modules.forget()
    assert core.caps().granted == frozenset()
    core.worker.run_pending("light")  # the backfill queued before it went stale
    [bf] = _jobs(core, "backfill", "done")
    assert bf["result"]["modules"] == [] and _jobs(core, "analyse") == []
    # back again: its needs backfill again
    _register(client, "fanscut", needs=["tags"])
    assert [j["payload"]["modules"] for j in _jobs(core, "backfill")] == [["tags"]]


def test_a_skipped_step_is_looked_at_again(core, lib) -> None:
    core.store.set_step(lib[0], "tags", state="off", detail="Tags need AI. Turn it on in Settings.")
    rows = core.store.step_rows(lib[0])
    assert stmod.step_info(rows, core.cfg, core.caps())["tags"]["state"] == "off"
    _cfg(core, ai={"enabled": True})
    assert stmod.step_info(rows, core.cfg, core.caps())["tags"]["state"] == "notrun"


def test_register_app_helper_with_a_heartbeat(client, core) -> None:
    m = MarcarrClient("http://testserver", session=client, max_retries=0)
    beats = threading.Event()
    calls = []
    real = m.register_app

    def counted(**kw):
        calls.append(kw)
        if len(calls) >= 3:
            beats.set()
        return real(**kw)

    m.register_app = counted  # type: ignore[method-assign]
    app = register_app("doblarr", ["subtitles"], client=m, version="1.0", heartbeat=True,
                       interval=0.05)
    try:
        assert app.reply.app.name == "doblarr" and app.reply.modules["subtitles"].enabled
        assert beats.wait(5), "no heartbeat"
    finally:
        app.stop()
    assert not app.thread.is_alive()
    assert calls[0] == {"name": "doblarr", "needs": ["subtitles"], "version": "1.0",
                        "base_url": "", "webhook_url": ""}
    assert [x.name for x in m.apps()] == ["doblarr"]
    assert next(x for x in m.modules() if x.module == "subtitles").requested_by == ["doblarr"]
    once = register_app("lister", client=m)
    assert once.thread is None


def test_a_failed_heartbeat_is_retried(client) -> None:
    m = MarcarrClient("http://testserver", session=client, max_retries=0)
    app = register_app("doblarr", client=m, heartbeat=True, interval=0.05)
    m.api = "http://testserver/nope"
    deadline = time.monotonic() + 5
    while app.last_error is None and time.monotonic() < deadline:
        time.sleep(0.02)
    app.stop()
    assert app.last_error is not None

"""Registry round 3: module changes pushed to an app's webhook_url (signed, SSRF-checked),
dependency-aware module status, backfill progress, DELETE /apps/{name}, an app reading
its own modules, and base_url "auto"."""

from __future__ import annotations

import ipaddress
import json
from concurrent.futures import Future

import pytest
import responses
from fastapi.testclient import TestClient

from marcarr.client import AppModules, MarcarrClient, Registration, verify_webhook
from marcarr.common import urlguard
from marcarr.server import create_app

HOOK = "http://127.0.0.1:6464/hooks/marcarr"


def _key(core, *scopes: str) -> dict[str, str]:
    return {"X-Api-Key": core.keys.add("app", list(scopes))["key"]}


def _cfg(core, **sections) -> None:
    new = core.cfg.model_copy(deep=True)
    for sec, vals in sections.items():
        part = getattr(new, sec)
        setattr(new, sec, type(part).model_validate({**part.model_dump(), **vals}))
    core.save_config(new)


def _steps(core, **steps: bool) -> None:
    _cfg(core, analysis={"steps": {**core.cfg.analysis.steps, **steps}})


@pytest.fixture()
def sync_pool(core, monkeypatch):
    """Run the webhook pool's work at once, so a test sees each push."""

    class Now:
        def submit(self, fn, *a, **kw):
            f: Future = Future()
            f.set_result(fn(*a, **kw))
            return f

    monkeypatch.setattr(core.events, "pool", Now())


def _register(client, headers=None, **manifest):
    body = {"name": "doblarr", "needs": ["scenes"], **manifest}
    r = client.post("/api/v1/apps/register", json=body, headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()


# -- pushes ----------------------------------------------------------------------------
@responses.activate
def test_module_changes_are_pushed_signed_and_only_once(client, core, sync_pool) -> None:
    responses.add(responses.POST, HOOK, status=204)
    reply = _register(client, webhook_url=HOOK, needs=["shots", "scenes"])
    secret = reply["webhook_secret"]
    assert len(secret) >= 32 and len(responses.calls) == 0  # the reply itself says it
    assert _register(client, webhook_url=HOOK, needs=["shots", "scenes"])["webhook_secret"] == secret

    _steps(core, scenes=False)
    assert len(responses.calls) == 1
    req = responses.calls[0].request
    raw = req.body if isinstance(req.body, bytes) else req.body.encode()
    assert verify_webhook(raw, secret, req.headers)
    assert req.headers["X-Marcarr-Event"] == "modules.changed"
    body = json.loads(raw)
    assert body["app"] == "doblarr" and body["event"] == "modules.changed"
    assert body["modules"]["scenes"]["state"] == "forced_off"
    assert body["modules"]["scenes"]["enabled"] is False and body["modules"]["shots"]["enabled"]

    _cfg(core, ai={"monthly_limit": 3.0})  # nothing about doblarr's modules changed
    assert len(responses.calls) == 1
    _steps(core, scenes=True)
    assert len(responses.calls) == 2
    assert json.loads(responses.calls[1].request.body)["modules"]["scenes"]["enabled"] is True


@responses.activate
def test_a_failed_push_is_tried_again_on_the_next_change(client, core, sync_pool) -> None:
    responses.add(responses.POST, HOOK, status=500)
    _register(client, webhook_url=HOOK)
    _steps(core, scenes=False)
    _cfg(core, ai={"monthly_limit": 3.0})  # same block, but the last one never arrived
    assert len(responses.calls) == 2


def test_a_push_never_goes_to_a_metadata_address(client, core, sync_pool, monkeypatch) -> None:
    _register(client, webhook_url="http://rebinds.example/hook")
    sent: list = []
    monkeypatch.setattr("requests.Session.post", lambda *a, **kw: sent.append(a))
    monkeypatch.setattr(urlguard, "resolve",
                        lambda host, port=None: [ipaddress.ip_address("169.254.169.254")])
    _steps(core, scenes=False)
    assert sent == []
    assert core.db.one("SELECT modules_sent FROM apps")["modules_sent"] != ""  # from the reply
    with pytest.raises(Exception):  # noqa: B017,PT011 - refused at register too
        core.apps.register({"name": "x", "webhook_url": "http://169.254.169.254/h"})


def test_entry_point_and_hookless_apps_get_no_push(client, core, sync_pool, monkeypatch) -> None:
    sent: list = []
    monkeypatch.setattr("requests.Session.post", lambda *a, **kw: sent.append(a))
    _register(client)  # no webhook_url
    core.apps.register({"name": "inproc", "needs": ["scenes"]}, source="entry_point", admin=True)
    _steps(core, scenes=False)
    assert sent == []
    inproc = core.apps.register({"name": "inproc"}, source="entry_point", admin=True)
    assert "webhook_secret" not in inproc


# -- dependency-aware status -----------------------------------------------------------
def test_a_module_whose_hard_input_is_off_is_blocked(client, core) -> None:
    _steps(core, shots=False)
    mods = _register(client, needs=["scenes", "tags"])["modules"]
    scenes = mods["scenes"]
    assert scenes["state"] == "blocked" and scenes["enabled"] is False
    assert scenes["blocked_by"] == ["shots"] and "shots is turned off" in scenes["reason"]
    over = {m["module"]: m for m in client.get("/api/v1/modules").json()}
    assert over["scenes"]["on"] is False and over["scenes"]["effective"] == "blocked"


def test_blocked_is_transitive(client, core) -> None:
    _steps(core, shots=False)
    _cfg(core, ai={"enabled": True, "model": "openai/gpt-4o-mini"})
    tags = next(m for m in client.get("/api/v1/modules").json() if m["module"] == "tags")
    assert tags["state"] == "blocked" and tags["blocked_by"] == ["scenes"]
    assert "scenes is blocked" in tags["reason"]


def test_a_soft_input_off_degrades_but_still_runs(client, core) -> None:
    _steps(core, subtitles=False)
    scenes = _register(client, needs=["scenes"])["modules"]["scenes"]
    assert scenes["enabled"] is True and scenes["state"] == "on"
    assert scenes["effective"] == "degraded" and scenes["degraded_by"] == ["subtitles"]
    assert scenes["reason"].startswith("Runs without subtitles")
    _steps(core, subtitles=True)
    again = _register(client, needs=["scenes"])["modules"]["scenes"]
    assert again["effective"] == "on" and again["degraded_by"] == [] and again["reason"]


# -- progress --------------------------------------------------------------------------
def _videos(core, n: int = 2) -> list[str]:
    vids = []
    for i in range(1, n + 1):
        tid = f"movie:tmdb:{i}"
        core.store.upsert_title({"id": tid, "type": "movie", "name": f"Film {i}",
                                 "sort_name": f"film {i}", "year": 2020, "tmdb_id": i})
        vids.append(core.store.upsert_video(tid, f"/media/film{i}.mkv",
                                            {"content_key": f"k{i}", "size": i, "duration": 60}, ""))
    return vids


def test_backfill_progress_per_module_and_per_app(client, core) -> None:
    vids = _videos(core)
    reply = _register(client, needs=["shots", "scenes"])
    assert reply["progress"] == {"needs": ["shots", "scenes"], "total": 4, "done": 0,
                                 "left": 4, "percent": 0.0}
    core.store.set_step(vids[0], "shots", state="done", finished_at="2026-11-28T10:00:00")
    core.store.set_step(vids[1], "shots", state="run", progress=0.5)
    core.modules.forget()
    bf = client.get("/api/v1/backfill").json()
    shots = bf["modules"]["shots"]
    assert (shots["total"], shots["done"], shots["running"], shots["left"]) == (2, 1, 1, 1)
    assert shots["percent"] == 50.0
    assert bf["apps"]["doblarr"]["done"] == 1 and bf["apps"]["doblarr"]["percent"] == 25.0


# -- an app's own routes ---------------------------------------------------------------
def test_an_app_reads_its_own_modules(client, core) -> None:
    mine, other = _key(core, "apps:register"), _key(core, "apps:register")
    _register(client, headers=mine)
    r = client.get("/api/v1/apps/doblarr/modules", headers=mine)
    assert r.status_code == 200 and r.json()["modules"]["scenes"]["enabled"] is True
    assert "webhook_secret" not in r.json()
    assert client.get("/api/v1/apps/doblarr/modules", headers=other).status_code == 403
    assert client.get("/api/v1/apps/doblarr/modules", headers=_key(core, "read")).status_code == 200
    assert client.get("/api/v1/apps/doblarr/modules").status_code == 200  # the person
    assert client.get("/api/v1/apps/nope/modules").status_code == 404
    bad = client.get("/api/v1/apps/doblarr/modules", headers={"X-Api-Key": "mk_" + "x" * 30})
    assert bad.status_code == 401
    m = MarcarrClient("http://testserver", session=client, max_retries=0)
    assert isinstance(m.app_modules("doblarr"), AppModules)


def test_delete_an_app(client, core, sync_pool, monkeypatch) -> None:
    mine, other = _key(core, "apps:register"), _key(core, "apps:register")
    _register(client, headers=mine)
    by_other = client.delete("/api/v1/apps/doblarr", headers=other)
    by_data_key = client.delete("/api/v1/apps/doblarr", headers=_key(core, "read", "run"))
    assert by_other.status_code == 403 and by_data_key.status_code == 403
    by_owner = client.delete("/api/v1/apps/doblarr", headers=mine)
    assert by_owner.json() == {"removed": "doblarr"}
    gone = client.get("/api/v1/apps/doblarr")
    again = client.delete("/api/v1/apps/doblarr")
    assert gone.status_code == 404 and again.status_code == 404
    _register(client, headers=mine)
    by_person = client.delete("/api/v1/apps/doblarr")
    assert by_person.status_code == 200
    core.apps.register({"name": "inproc", "needs": []}, source="entry_point", admin=True)
    installed = client.delete("/api/v1/apps/inproc")
    assert installed.status_code == 409


def test_removing_an_app_tells_the_others(client, core, sync_pool) -> None:
    with responses.RequestsMock() as rsps:
        rsps.add(responses.POST, HOOK, status=200)
        _register(client, name="doblarr", needs=["tags"], webhook_url=HOOK)
        _cfg(core, ai={"enabled": False, "model": "openai/gpt-4o-mini"})
        _cfg(core, apps={"approved": {"tags": ["fanscut"]}})
        _register(client, name="fanscut", needs=["tags"])
        before = len(rsps.calls)
        client.delete("/api/v1/apps/fanscut")
        pushed = [json.loads(c.request.body) for c in rsps.calls[before:]]
        assert pushed and pushed[-1]["app"] == "doblarr"
        assert pushed[-1]["modules"]["tags"]["state"] == "needs_approval"


# -- base_url "auto" -------------------------------------------------------------------
def test_base_url_auto_uses_the_callers_address(core) -> None:
    h = _key(core, "apps:register")
    remote = TestClient(create_app(core), client=("192.168.1.40", 51000))
    app = _register(remote, headers=h, base_url="auto", port=8080,
                    webhook_url="/hooks/marcarr")["app"]
    assert app["base_url"] == "http://192.168.1.40:8080"
    assert app["webhook_url"] == "http://192.168.1.40:8080/hooks/marcarr"
    r = remote.post("/api/v1/apps/register", headers=h, json={"name": "doblarr", "base_url": "auto"})
    assert r.status_code == 400 and "port" in r.json()["detail"]
    r = remote.post("/api/v1/apps/register", headers=h, json={"name": "doblarr", "webhook_url": "/h"})
    assert r.status_code == 400 and "base_url" in r.json()["detail"]


def test_base_url_auto_trusts_only_trusted_proxies(core) -> None:
    h = _key(core, "apps:register")
    fwd = {**h, "X-Forwarded-For": "192.168.1.77"}
    spoofed = TestClient(create_app(core), client=("192.168.1.40", 51000))
    app = _register(spoofed, headers=fwd, base_url="auto", port=9000)["app"]
    assert app["base_url"] == "http://192.168.1.40:9000"  # a stranger's header is ignored
    _cfg(core, server={"trusted_proxies": ["10.0.0.1"]})
    proxied = TestClient(create_app(core), client=("10.0.0.1", 443))
    app = _register(proxied, headers=fwd, base_url="auto", port=9000)["app"]
    assert app["base_url"] == "http://192.168.1.77:9000"


def test_base_url_auto_ipv6_and_the_client_helper(core, client) -> None:
    reply = core.apps.register({"name": "six", "base_url": "auto", "port": 81},
                               client_ip="fd00::5", admin=True)
    assert reply["app"]["base_url"] == "http://[fd00::5]:81"
    with pytest.raises(Exception, match="metadata"):
        core.apps.register({"name": "meta", "base_url": "auto", "port": 80},
                           client_ip="169.254.169.254", admin=True)
    m = MarcarrClient("http://testserver", session=client, max_retries=0)
    got = m.register_app("doblarr", ["scenes"], base_url="auto", port=7000)
    assert isinstance(got, Registration) and got.app.base_url == "http://testclient:7000"
    assert got.webhook_secret and got.progress is not None
    m.remove_app("doblarr")
    assert [a.name for a in m.apps()] == ["six"]
    assert "modules" in m.backfill()

"""App registration: the apps table, POST /apps/register (idempotent, a heartbeat),
the apps:register scope, entry-point apps and what each module needs."""

from __future__ import annotations

import datetime as _dt

import pytest

from marcarr import apps as appsmod
from marcarr import deps
from marcarr.schema import MIGRATIONS

MANIFEST = {"name": "Doblarr", "version": "1.4.0", "base_url": "http://doblarr:8080",
            "webhook_url": "http://192.168.1.20:8080/hooks/marcarr", "needs": ["subtitles", "scenes"]}


def _key(core, *scopes: str) -> dict[str, str]:
    return {"X-Api-Key": core.keys.add("app", list(scopes))["key"]}


def test_the_table_comes_from_a_migration(core) -> None:
    assert core.db.version == len(MIGRATIONS)
    cols = {r["name"] for r in core.db.query("PRAGMA table_info(apps)")}
    assert {"name", "version", "needs", "base_url", "webhook_url", "last_seen", "status"} <= cols


def test_register_is_an_idempotent_upsert(client, core) -> None:
    r = client.post("/api/v1/apps/register", json=MANIFEST)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["app"]["name"] == "doblarr" and body["app"]["status"] == "active"
    assert {m: v["status"] for m, v in body["modules"].items()} == {"subtitles": "available",
                                                                     "scenes": "available"}
    assert body["modules"]["scenes"]["enabled"] is True and body["modules"]["scenes"]["state"] == "on"
    assert body["heartbeat_seconds"] < body["stale_after_seconds"]
    first = body["app"]["first_seen"]
    core.db.execute("UPDATE apps SET last_seen = '2020-01-01T00:00:00'")
    again = client.post("/api/v1/apps/register", json={**MANIFEST, "version": "1.5.0",
                                                         "needs": ["shots"]}).json()["app"]
    assert again["version"] == "1.5.0" and again["needs"] == ["shots"]
    assert again["first_seen"] == first and again["last_seen"] > "2020"
    assert [a["name"] for a in client.get("/api/v1/apps").json()] == ["doblarr"]
    assert client.get("/api/v1/apps/doblarr").json()["version"] == "1.5.0"
    assert client.get("/api/v1/apps/nope").status_code == 404


def test_module_status_names_the_missing_extra(client, monkeypatch) -> None:
    real = deps._importable
    monkeypatch.setattr(deps, "_importable", lambda m: m != "cv2" and real(m))
    mods = client.post("/api/v1/apps/register", json={**MANIFEST, "needs": ["faces", "tags", "wat"]}
                       ).json()["modules"]
    assert mods["faces"]["status"] == "missing_extra" and mods["faces"]["extras"] == ["faces"]
    assert mods["faces"]["install"] == 'pip install "marcarr[faces]"'
    assert mods["tags"]["status"] == "available"
    assert mods["wat"]["status"] == "unknown"
    assert client.get("/api/v1/apps/doblarr").json()["needs"] == ["faces", "tags"]  # unknown not kept


def test_the_register_scope_allows_nothing_else(client, core) -> None:
    h = _key(core, "apps:register")
    assert client.post("/api/v1/apps/register", headers=h, json=MANIFEST).status_code == 200
    for path in ("/api/v1/status", "/api/v1/titles", "/api/v1/apps", "/api/v1/tags"):
        assert client.get(path, headers=h).status_code == 403, path
    assert client.post("/api/v1/activity/analyse", headers=h).status_code == 403
    assert client.get("/api/v1/settings", headers=h).status_code == 403
    # a data key may read the list, but may not register
    reader = _key(core, "read", "propose")
    assert client.get("/api/v1/apps", headers=reader).status_code == 200
    assert client.post("/api/v1/apps/register", headers=reader, json=MANIFEST).status_code == 403


def test_a_name_stays_with_the_key_that_registered_it(client, core) -> None:
    mine, other = _key(core, "apps:register"), _key(core, "apps:register")
    assert client.post("/api/v1/apps/register", headers=mine, json=MANIFEST).status_code == 200
    assert client.post("/api/v1/apps/register", headers=mine, json=MANIFEST).status_code == 200
    r = client.post("/api/v1/apps/register", headers=other, json=MANIFEST)
    assert r.status_code == 409 and "another key" in r.json()["detail"]
    assert client.post("/api/v1/apps/register", json=MANIFEST).status_code == 200  # the person may


@pytest.mark.parametrize(("change", "word"), [
    ({"webhook_url": "http://169.254.169.254/latest"}, "metadata"),
    ({"base_url": "file:///etc/passwd"}, "http"),
    ({"name": "Not a name!"}, "name"),
    ({"name": ""}, "name"),
    ({"needs": ["shots"] * 21}, "needs"),
])
def test_bad_manifests_are_refused(client, change, word) -> None:
    r = client.post("/api/v1/apps/register", json={**MANIFEST, **change})
    assert r.status_code == 400 and word in r.json()["detail"].lower(), r.text
    assert client.get("/api/v1/apps").json() == []


def test_apps_go_stale_without_a_heartbeat(client, core) -> None:
    client.post("/api/v1/apps/register", json=MANIFEST)
    old = (_dt.datetime.now() - appsmod.STALE_AFTER - _dt.timedelta(hours=1)).isoformat(timespec="seconds")
    core.db.execute("UPDATE apps SET last_seen = ?", (old,))
    assert core.apps.list()[0]["status"] == "stale" and core.apps.active() == []
    assert core.db.one("SELECT status FROM apps")["status"] == "stale"
    client.post("/api/v1/apps/register", json=MANIFEST)  # the heartbeat brings it back
    assert core.apps.list()[0]["status"] == "active"


class _EP:
    def __init__(self, name, value):
        self.name = name
        self._value = value

    def load(self):
        if isinstance(self._value, Exception):
            raise self._value
        return self._value


def test_entry_point_apps_are_registered_at_start(client, core, monkeypatch) -> None:
    eps = [_EP("fanscut", {"version": "2.0", "needs": ["shots", "faces"]}),
           _EP("lister", lambda: {"name": "Lister", "needs": ["cast"]}),
           _EP("broken", ImportError("no module"))]
    monkeypatch.setattr(appsmod.metadata, "entry_points", lambda group: eps)
    assert core.apps.scan_entry_points() == ["fanscut", "lister"]
    got = {a["name"]: a for a in client.get("/api/v1/apps").json()}
    assert got["fanscut"]["source"] == "entry_point" and got["fanscut"]["needs"] == ["shots", "faces"]
    assert got["lister"]["status"] == "active"
    # an installed app's name cannot be taken over HTTP, even by the register scope
    h = _key(core, "apps:register")
    assert client.post("/api/v1/apps/register", headers=h, json={"name": "fanscut"}).status_code == 409
    # uninstalled: stale, its row kept
    monkeypatch.setattr(appsmod.metadata, "entry_points", lambda group: eps[:1])
    core.apps.scan_entry_points()
    assert core.apps.get("lister")["status"] == "stale"


def test_start_survives_a_broken_entry_point_list(tmp_path, monkeypatch) -> None:
    from marcarr import api

    def boom(group):
        raise RuntimeError("broken metadata")

    monkeypatch.setattr(appsmod.metadata, "entry_points", boom)
    c = api.make_core({"server": {"data_dir": str(tmp_path / "d")}, "setup_done": True})
    assert c.apps.list() == []
    c.close()


def test_missing_extras_per_module(monkeypatch) -> None:
    monkeypatch.setattr(deps, "_importable", lambda m: False)
    assert deps.missing_extras("faces") == ["analysis", "faces"]
    assert deps.missing_extras("scenes") == []
    assert deps.install_hint(["analysis", "faces"]) == 'pip install "marcarr[analysis,faces]"'

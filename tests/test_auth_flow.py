"""Signing in (0.2.0): first-run setup, the admin key, web sessions, remote callers,
reverse proxies, and the upgrade path for installs made before there was an admin key."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marcarr import cli
from marcarr.common.security import set_trusted_proxies
from marcarr.core import Core
from marcarr.server import create_app

API = "/api/v1"
REMOTE = ("192.168.1.50", 5555)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch):
    for name in ("MARCARR_ADMIN_KEY", "MARCARR_ADMIN_KEY_FILE", "MARCARR_TRUSTED_PROXIES"):
        monkeypatch.delenv(name, raising=False)
    yield
    set_trusted_proxies([])


def remote(core: Core, **kw) -> TestClient:
    return TestClient(create_app(core), client=REMOTE, **kw)


def local(core: Core) -> TestClient:
    return TestClient(create_app(core))


def loopback(core: Core) -> TestClient:
    return TestClient(create_app(core), client=("127.0.0.1", 4000))


# -- first run ---------------------------------------------------------------------------
def test_setup_mode_local_open_remote_refused(core: Core) -> None:
    assert not core.keys.admin_exists()
    assert local(core).get(f"{API}/settings").status_code == 200
    assert loopback(core).get(f"{API}/settings").status_code == 200
    r = remote(core)
    res = r.get(f"{API}/status")
    assert res.status_code == 401 and "setup code" in res.json()["detail"]
    assert r.get(f"{API}/health").status_code == 200  # health checks stay open
    st = r.get(f"{API}/auth/state").json()
    assert st == {"setup_done": False, "signed_in": False, "local": False, "open": False,
                  "admin_from_env": False, "trust_localhost": True}


def test_setup_from_this_machine_makes_admin_key_and_session(core: Core) -> None:
    c = local(core)
    res = c.post(f"{API}/auth/setup", json={})
    assert res.status_code == 200
    key = res.json()["key"]
    assert key.startswith("mk_") and core.keys.is_admin(key)
    assert "marcarr_session" in res.cookies
    assert c.post(f"{API}/auth/setup", json={}).status_code == 409  # only once
    # the admin key opens everything for a remote caller
    r = remote(core)
    assert r.get(f"{API}/settings").status_code == 401
    assert r.get(f"{API}/settings", headers={"X-Api-Key": key}).status_code == 200
    assert r.get(f"{API}/settings", headers={"Authorization": f"Bearer {key}"}).status_code == 200
    # it is not listed as an app key that can be renamed away
    assert any(k["admin"] for k in c.get(f"{API}/keys").json())


def test_setup_from_another_machine_needs_the_setup_code(core: Core) -> None:
    r = remote(core)
    assert r.post(f"{API}/auth/setup", json={}).status_code == 403
    assert r.post(f"{API}/auth/setup", json={"code": "nope"}).status_code == 403
    res = r.post(f"{API}/auth/setup", json={"code": core.setup_code.lower()})
    assert res.status_code == 200
    # the cookie set by setup signs this browser in
    assert r.get(f"{API}/settings").status_code == 200
    assert r.get(f"{API}/auth/state").json()["signed_in"] is True


def test_login_logout_and_renew_signs_others_out(core: Core) -> None:
    key = core.keys.make_admin()["key"]
    a, b = remote(core), remote(core)
    assert a.post(f"{API}/auth/login", json={"key": "mk_wrong"}).status_code == 401
    assert a.post(f"{API}/auth/login", json={"key": key}).status_code == 200
    assert b.post(f"{API}/auth/login", json={"key": key}).status_code == 200
    assert a.get(f"{API}/settings").status_code == 200
    assert b.get(f"{API}/settings").status_code == 200
    new = a.post(f"{API}/auth/admin-key").json()["key"]
    assert new != key and not core.keys.is_admin(key) and core.keys.is_admin(new)
    assert a.get(f"{API}/settings").status_code == 200  # this browser stays in
    assert b.get(f"{API}/settings").status_code == 401  # everyone else is out
    a.post(f"{API}/auth/logout")
    assert a.get(f"{API}/settings").status_code == 401


def test_forged_or_expired_session_is_refused(core: Core) -> None:
    core.keys.make_admin()
    good = core.keys.new_session()
    assert core.keys.check_session(good)
    exp = good.split(".")[1]
    assert not core.keys.check_session(f"s1.{exp}.{'0' * 64}")
    assert not core.keys.check_session(f"s1.1.{good.split('.')[2]}")
    assert not core.keys.check_session("garbage")
    r = remote(core, cookies={"marcarr_session": f"s1.{exp}.{'0' * 64}"})
    assert r.get(f"{API}/settings").status_code == 401


# -- keys from the environment / the CLI ---------------------------------------------------
def test_admin_key_from_env_and_file(core: Core, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("MARCARR_ADMIN_KEY", "env-admin-key-for-tests")
    assert core.keys.admin_exists()
    r = remote(core)
    assert r.get(f"{API}/settings").status_code == 401
    assert r.get(f"{API}/settings", headers={"X-Api-Key": "env-admin-key-for-tests"}).status_code == 200
    assert r.get(f"{API}/auth/state").json()["admin_from_env"] is True
    monkeypatch.delenv("MARCARR_ADMIN_KEY")
    f = tmp_path / "admin_key"
    f.write_text("file-admin-key-for-tests\n")
    monkeypatch.setenv("MARCARR_ADMIN_KEY_FILE", str(f))
    assert r.get(f"{API}/settings", headers={"X-Api-Key": "file-admin-key-for-tests"}).status_code == 200
    monkeypatch.setenv("MARCARR_ADMIN_KEY_FILE", str(tmp_path / "missing"))
    assert not core.keys.env_admin_key()


def test_cli_admin_key(core: Core, tmp_path: Path, capsys) -> None:
    cfg = tmp_path / "config.yaml"
    cfg.write_text(f"server:\n  data_dir: {(tmp_path / 'data').as_posix()}\n")
    assert cli.main(["--config", str(cfg), "admin-key"]) == 0
    out = capsys.readouterr()
    key = out.out.strip()
    assert key.startswith("mk_") and "not shown again" in out.err
    assert core.keys.is_admin(key)  # the same database the server uses
    assert remote(core).get(f"{API}/status", headers={"X-Api-Key": key}).status_code == 200


def test_key_in_url_is_refused(core: Core) -> None:
    key = core.keys.make_admin()["key"]
    res = remote(core).get(f"{API}/status?apikey={key}")
    assert res.status_code == 400 and "header" in res.json()["detail"]


# -- what remote callers may do -----------------------------------------------------------
MEDIA = ["/titles/x/poster", "/videos/x/scenes/1/still.jpg", "/videos/x/frame.jpg?t=1",
         "/videos/x/clip.mp4?start=0&end=1", "/people/x/photo", "/faces/x/crop.jpg"]


@pytest.mark.parametrize("path", MEDIA)
def test_media_routes_need_a_key_from_elsewhere(core: Core, path: str) -> None:
    core.keys.make_admin()
    assert remote(core).get(API + path).status_code == 401
    k = core.keys.add("Viewer", ["read"])["key"]
    assert remote(core).get(API + path, headers={"X-Api-Key": k}).status_code != 401


def test_scope_denial_for_remote_app_keys(core: Core) -> None:
    core.keys.make_admin()
    k = core.keys.add("Doblarr", ["read"])["key"]
    r = remote(core, headers={"X-Api-Key": k})
    assert r.get(f"{API}/status").status_code == 200
    assert r.post(f"{API}/activity/pause").status_code == 403  # run
    assert r.post(f"{API}/library/scan").status_code == 403
    assert r.get(f"{API}/settings").status_code == 403  # the person's own routes
    assert r.get(f"{API}/keys").status_code == 403
    assert r.post(f"{API}/auth/admin-key").status_code == 403
    runner = core.keys.add("Runner", ["run"])["key"]
    rr = remote(core, headers={"X-Api-Key": runner})
    assert rr.post(f"{API}/activity/pause").status_code == 200
    assert rr.get(f"{API}/status").status_code == 200  # every key may read
    assert rr.get(f"{API}/webhooks").status_code == 403
    bad = remote(core, headers={"X-Api-Key": "mk_notakey"})
    assert bad.get(f"{API}/status").status_code == 401


def test_origin_matching_host_no_longer_opens_the_api(core: Core) -> None:
    core.keys.make_admin()
    r = remote(core)
    res = r.get(f"{API}/settings", headers={"Origin": "http://testserver",
                                           "Sec-Fetch-Site": "same-origin"})
    assert res.status_code == 401


# -- this machine, reverse proxies ----------------------------------------------------------
def test_after_setup_localhost_stays_open_unless_turned_off(core: Core) -> None:
    core.keys.make_admin()
    assert loopback(core).get(f"{API}/settings").status_code == 200
    core.cfg.server.trust_localhost = False
    res = loopback(core).get(f"{API}/settings")
    assert res.status_code == 401 and "Sign in" in res.json()["detail"]


def test_loopback_proxy_is_not_local(core: Core) -> None:
    core.keys.make_admin()
    c = loopback(core)
    # a reverse proxy on this machine passing on someone else's request
    res = c.get(f"{API}/settings", headers={"X-Forwarded-For": "203.0.113.9"})
    assert res.status_code == 401
    res = c.get(f"{API}/settings", headers={"Forwarded": "for=203.0.113.9"})
    assert res.status_code == 401
    assert c.get(f"{API}/auth/state", headers={"X-Real-IP": "203.0.113.9"}).json()["local"] is False


def test_trusted_proxy_forwarding_loopback_is_local(core: Core) -> None:
    core.keys.make_admin()
    set_trusted_proxies(["127.0.0.1/32"])
    c = loopback(core)
    assert c.get(f"{API}/settings", headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 200
    assert c.get(f"{API}/settings", headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 401
    # a remote peer cannot claim to be loopback
    r = remote(core)
    assert r.get(f"{API}/settings", headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 401


# -- upgrading an install from before 0.2.0 ---------------------------------------------------
def test_upgrade_existing_install_is_not_silently_locked_out(core: Core) -> None:
    # 0.1.x: no admin key, app keys made earlier, Docker on 0.0.0.0
    old = core.keys.add("FansCut", ["read", "propose"])["key"]
    assert not core.keys.admin_exists()
    notice = "\n".join(core.auth_notice("0.0.0.0", 7470))
    assert core.setup_code in notice and "MARCARR_ADMIN_KEY" in notice
    assert "admin-key" in notice and "SECURITY.md" in notice
    assert "SECURITY.md" not in "\n".join(core.auth_notice("127.0.0.1", 7470))
    # earlier app keys keep working from anywhere
    assert remote(core).get(f"{API}/status", headers={"X-Api-Key": old}).status_code == 200
    # the web page from another machine is told how to get in, and the setup code works
    r = remote(core)
    assert r.get(f"{API}/auth/state").json()["setup_done"] is False
    assert r.post(f"{API}/auth/setup", json={"code": core.setup_code}).status_code == 200
    assert core.auth_notice("0.0.0.0", 7470) == []
    assert remote(core).get(f"{API}/status", headers={"X-Api-Key": old}).status_code == 200

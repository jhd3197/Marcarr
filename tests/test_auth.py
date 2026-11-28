"""API keys: storage, and what each scope may do through the HTTP API."""

from __future__ import annotations

import pytest

from marcarr.auth import SCOPES, Keys
from marcarr.common.errors import MarcarrError, NotFoundError


def test_keys_are_stored_hashed_and_checked(core) -> None:
    keys: Keys = core.keys
    k = keys.add("  Doblarr  ", ["read", "propose"])
    assert k["key"].startswith("mk_") and k["prefix"] == k["key"][:7]
    assert k["name"] == "Doblarr" and k["scopes"] == ["read", "propose"]
    row = core.db.one("SELECT * FROM api_keys WHERE id = ?", (k["id"],))
    assert k["key"] not in tuple(row)  # only the hash is kept
    who = keys.check(k["key"])
    assert who is not None and who["id"] == k["id"]
    assert keys.get(k["id"])["last_used"]  # checking a key notes when it was used
    assert keys.check("mk_nope") is None
    assert "key" not in keys.list()[0]


def test_add_validates(core) -> None:
    with pytest.raises(MarcarrError, match="name"):
        core.keys.add("   ", ["read"])
    with pytest.raises(MarcarrError, match="unknown scope"):
        core.keys.add("x", ["read", "admin"])
    assert core.keys.add("x", [])["scopes"] == ["read"]
    assert set(SCOPES) == {"read", "propose", "review", "run", "apps:register"}
    assert core.keys.add("r", ["apps:register"])["scopes"] == ["apps:register"]


def test_renew_and_delete(core) -> None:
    k = core.keys.add("FansCut", ["read"])
    new = core.keys.renew(k["id"])
    assert new["key"] != k["key"] and new["id"] == k["id"]
    assert core.keys.check(k["key"]) is None and core.keys.check(new["key"]) is not None
    core.keys.delete(k["id"])
    assert core.keys.check(new["key"]) is None
    with pytest.raises(NotFoundError):
        core.keys.delete(k["id"])
    with pytest.raises(NotFoundError):
        core.keys.renew("missing")


def _h(core, *scopes: str) -> dict[str, str]:
    return {"X-Api-Key": core.keys.add("app", list(scopes))["key"]}


def test_a_propose_key_may_not_run_review_or_use_ui_routes(client, core) -> None:
    h = _h(core, "read", "propose")
    assert client.get("/api/v1/status", headers=h).status_code == 200
    assert client.post("/api/v1/activity/analyse", headers=h, json={}).status_code == 403
    assert client.post("/api/v1/library/scan", headers=h).status_code == 403
    assert client.post("/api/v1/tags/1/keep", headers=h).status_code == 403
    for method, path in [("GET", "/api/v1/settings"), ("PUT", "/api/v1/settings"),
                         ("GET", "/api/v1/webhooks"), ("POST", "/api/v1/webhooks"),
                         ("GET", "/api/v1/keys"), ("POST", "/api/v1/keys")]:
        r = client.request(method, path, headers=h, json={})
        assert r.status_code == 403, (method, path, r.status_code)


def test_even_an_all_scopes_key_cannot_manage_keys_or_settings(client, core) -> None:
    h = _h(core, *SCOPES)
    assert client.get("/api/v1/settings", headers=h).status_code == 403
    assert client.post("/api/v1/keys", headers=h, json={"name": "x"}).status_code == 403
    assert client.post("/api/v1/activity/pause", headers=h).status_code != 403


def test_unknown_renewed_and_deleted_keys_are_401(client, core) -> None:
    assert client.get("/api/v1/status", headers={"X-Api-Key": "mk_nope"}).status_code == 401
    k = core.keys.add("app", ["read"])
    core.keys.renew(k["id"])
    assert client.get("/api/v1/status", headers={"X-Api-Key": k["key"]}).status_code == 401

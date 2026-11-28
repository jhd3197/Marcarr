"""Request guards: Host check (DNS rebinding), cross-site blocking, headers, rate limits."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from marcarr.common import security
from marcarr.core import Core
from marcarr.server import create_app


@pytest.mark.parametrize("host", [
    "localhost", "localhost:7470", "127.0.0.1:7470", "[::1]:7470", "192.168.1.20:7470",
    "10.0.0.5", "172.17.0.2:7470", "marcarr:7470", "nas", "marcarr.local", "box.lan:7470",
    "media.home.arpa", "testserver", "169.254.10.10",
])
def test_lan_hosts_are_served(host: str) -> None:
    assert security.host_allowed(host)


@pytest.mark.parametrize("host", [
    "evil.example", "evil.example:7470", "127.0.0.1.nip.io", "8.8.8.8", "[2001:4860::8888]",
    "marcarr.example.com", "",
])
def test_public_hosts_need_listing(host: str) -> None:
    assert not security.host_allowed(host)


def test_allowed_hosts_list_and_wildcards(monkeypatch: pytest.MonkeyPatch) -> None:
    assert security.host_allowed("marcarr.example.com", ["marcarr.example.com"])
    assert security.host_allowed("marcarr.example.com:443", ["Marcarr.Example.com"])
    assert security.host_allowed("a.example.com", [".example.com"])
    assert security.host_allowed("anything.test", ["*"])
    assert not security.host_allowed("other.example", ["marcarr.example.com"])
    monkeypatch.setenv("MARCARR_ALLOWED_HOSTS", "a.example, b.example")
    assert security.env_allowed_hosts() == ["a.example", "b.example"]


def test_rebinding_host_is_refused(client: TestClient) -> None:
    r = client.get("/api/v1/status", headers={"Host": "evil.example:7470"})
    assert r.status_code == 421
    assert r.json()["code"] == "bad_host"
    assert "MARCARR_ALLOWED_HOSTS" in r.json()["detail"]
    assert client.get("/api/v1/status").status_code == 200


def test_configured_and_env_hosts_are_served(core: Core, monkeypatch: pytest.MonkeyPatch) -> None:
    c = TestClient(create_app(core))
    assert c.get("/api/v1/status", headers={"Host": "marcarr.example.com"}).status_code == 421
    core.cfg.server.allowed_hosts = ["marcarr.example.com"]
    assert c.get("/api/v1/status", headers={"Host": "marcarr.example.com"}).status_code == 200
    core.cfg.server.allowed_hosts = []
    monkeypatch.setenv("MARCARR_ALLOWED_HOSTS", "marcarr.example.com")
    assert c.get("/api/v1/status", headers={"Host": "marcarr.example.com"}).status_code == 200


def test_ui_files_are_guarded_too(client: TestClient) -> None:
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 421


@pytest.mark.parametrize("headers", [
    {"Origin": "http://evil.example"},
    {"Origin": "null"},
    {"Sec-Fetch-Site": "cross-site"},
    {"Origin": "http://testserver:9999"},
])
def test_cross_site_writes_are_refused(client: TestClient, headers: dict[str, str]) -> None:
    r = client.put("/api/v1/settings", json={"server": {"require_key": True}}, headers=headers)
    assert r.status_code == 403
    assert r.json()["code"] == "cross_site"
    assert client.get("/api/v1/settings").json()["server"]["require_key"] is False


def test_same_origin_and_originless_writes_pass(client: TestClient) -> None:
    ok = {"general": {"theme": "light"}}
    assert client.put("/api/v1/settings", json=ok,
                      headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"}
                      ).status_code == 200
    assert client.put("/api/v1/settings", json=ok).status_code == 200  # curl, other apps


def test_cross_site_reads_still_work(client: TestClient) -> None:
    # A GET changes nothing; a cross-site page cannot read the answer without CORS.
    assert client.get("/api/v1/status", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200


def test_security_headers(client: TestClient) -> None:
    r = client.get("/api/v1/status")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]


def test_allowed_hosts_cannot_be_changed_over_http(client: TestClient) -> None:
    r = client.put("/api/v1/settings", json={"server": {"allowed_hosts": ["*"]}})
    assert r.status_code == 400


def test_rate_limit_bucket() -> None:
    security.reset_rate_limits()
    for _ in range(3):
        security.take("t", "1.2.3.4", 3, 60)
    with pytest.raises(security.RateLimited):
        security.take("t", "1.2.3.4", 3, 60)
    security.take("t", "5.6.7.8", 3, 60)  # per client


def test_key_minting_is_rate_limited(client: TestClient) -> None:
    codes = [client.post("/api/v1/keys", json={"name": f"app{i}"}).status_code for i in range(12)]
    assert codes[:10] == [200] * 10
    assert codes[-1] == 429


def test_wrong_keys_are_rate_limited(client: TestClient) -> None:
    codes = [client.get("/api/v1/status", headers={"X-Api-Key": "mk_wrong"}).status_code
             for _ in range(22)]
    assert codes[0] == 401
    assert codes[-1] == 429

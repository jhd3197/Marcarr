"""A saved secret follows its server: a new port or path keeps it, a new host or
scheme needs it typed again (the 0.2.0 rule against shipping it elsewhere)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from marcarr.common.config import MASK, same_server, url_server
from marcarr.common.errors import ConfigError
from marcarr.config import Config
from marcarr.core import Core
from marcarr.server import create_app

TOKEN = "plex-token-123456"
KEY = "sk-local-1234567890"


@pytest.mark.parametrize(("a", "b"), [
    ("http://192.168.1.10:32400", "http://192.168.1.10:32401"),
    ("http://192.168.1.10:32400", "http://192.168.1.10:32400/plex"),
    ("http://192.168.1.10:32400", "192.168.1.10:8080"),
    ("http://Plex.LAN:32400", "http://plex.lan.:32400/"),
    ("https://api.example.com/v1", "https://api.example.com:8443/v2"),
    ("http://[::1]:1234/v1", "http://[::1]:5678/"),
])
def test_same_server(a, b) -> None:
    assert same_server(a, b)


@pytest.mark.parametrize(("a", "b"), [
    ("http://192.168.1.10:32400", "http://192.168.1.11:32400"),
    ("http://192.168.1.10:32400", "https://192.168.1.10:32400"),  # scheme change
    ("https://api.example.com/v1", "http://api.example.com/v1"),  # downgrade
    ("http://plex.lan:32400", "http://plex.lan.evil.example:32400"),
    ("http://192.168.1.10:32400", "http://192.168.1.10@evil.example:32400"),  # userinfo trick
    ("http://192.168.1.10:32400", "http://evil.example/192.168.1.10:32400"),
    ("http://192.168.1.10:32400", "http://192.168.1.10:99999"),  # does not parse: no match
])
def test_different_server(a, b) -> None:
    assert not same_server(a, b)


def test_url_server() -> None:
    assert url_server("HTTP://Plex:32400/web") == "http://plex"
    assert url_server("") == ""


def _cfg() -> Config:
    return Config.model_validate({
        "plex": {"url": "http://192.168.1.10:32400", "token": TOKEN},
        "ai": {"base_url": "http://127.0.0.1:1234/v1", "api_key": KEY}})


def test_a_new_port_or_path_keeps_the_secret() -> None:
    cfg = _cfg()
    out = cfg.merge_update({"plex": {"url": "http://192.168.1.10:32401", "token": MASK}})
    assert out.plex.token == TOKEN and out.plex.url.endswith(":32401")
    out = cfg.merge_update({"ai": {"base_url": "http://127.0.0.1:8080/api/v1"}})
    assert out.ai.api_key == KEY


@pytest.mark.parametrize("url", ["http://192.168.1.99:32400", "https://192.168.1.10:32400",
                                 "http://evil.example:32400"])
def test_a_new_host_or_scheme_needs_the_secret_again(url) -> None:
    cfg = _cfg()
    with pytest.raises(ConfigError, match="plex.token"):
        cfg.merge_update({"plex": {"url": url, "token": MASK}})
    with pytest.raises(ConfigError, match="plex.token"):
        cfg.merge_update({"plex": {"url": url}})
    typed = cfg.merge_update({"plex": {"url": url, "token": "new-token-999"}})
    assert typed.plex.token == "new-token-999"


def test_ai_key_follows_the_host() -> None:
    with pytest.raises(ConfigError, match="ai.api_key"):
        _cfg().merge_update({"ai": {"base_url": "https://evil.example:1234/v1"}})


@pytest.fixture()
def sclient(tmp_path):
    c = Core(Config.model_validate({**_cfg().dump(), "server": {"data_dir": str(tmp_path / "d")},
                                    "setup_done": True}), tmp_path / "config.yaml",
             start_worker=False)
    yield TestClient(create_app(c)), c
    c.close()


def test_through_the_settings_api(sclient) -> None:
    http, c = sclient
    r = http.put("/api/v1/settings", json={"plex": {"url": "http://192.168.1.10:32402", "token": MASK}})
    assert r.status_code == 200 and c.cfg.plex.token == TOKEN
    r = http.put("/api/v1/settings", json={"plex": {"url": "http://10.9.9.9:32402", "token": MASK}})
    assert r.status_code == 400 and c.cfg.plex.url == "http://192.168.1.10:32402"


def test_plex_test_uses_the_saved_token_only_on_its_host(sclient, monkeypatch) -> None:
    import marcarr.routes.system as system

    http, _ = sclient
    sent: list[tuple[str, str]] = []

    class Fake:
        def __init__(self, url: str, token: str, timeout: float = 10, **kw):
            sent.append((url, token))

        def identity(self):
            return {"friendlyName": "x"}

        def sections(self):
            return []

    monkeypatch.setattr(system, "PlexClient", Fake)
    assert http.post("/api/v1/settings/plex/test",
                     json={"url": "http://192.168.1.10:32499", "token": MASK}).json()["ok"]
    assert sent == [("http://192.168.1.10:32499", TOKEN)]
    r = http.post("/api/v1/settings/plex/test", json={"url": "http://10.9.9.9:32400"}).json()
    assert r["ok"] is False and "again" in r["error"] and len(sent) == 1

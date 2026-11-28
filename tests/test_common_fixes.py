"""marcarr.common gaps found while FansCut moved onto it: the proxy, config backups,
file migrations, read-only fields per caller, echoed settings, rowcounts, and the
client's timeout with a non-requests session."""

from __future__ import annotations

import os
import sys
import warnings
from typing import ClassVar

import pytest
import requests
import yaml
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from marcarr import api
from marcarr.client import MarcarrClient
from marcarr.common.clients import PlexClient, SonarrClient
from marcarr.common.config import MASK, ConfigBase, Secret
from marcarr.common.db import Database
from marcarr.common.errors import ConfigError
from marcarr.common.net import NetworkCfg, apply_proxy, is_local, proxies_for
from marcarr.config import Config

# -- proxy ------------------------------------------------------------------------------


@pytest.mark.parametrize("url", [
    "http://localhost:32400", "http://127.0.0.1:8989", "http://192.168.1.20:7878",
    "http://10.0.0.5", "http://172.17.0.2:9000", "http://sonarr:8989", "http://nas.lan",
    "http://plex.local:32400", "http://[::1]:7470", "http://169.254.1.1", "192.168.1.2:32400",
])
def test_local_targets(url) -> None:
    assert is_local(url)


@pytest.mark.parametrize("url", ["https://api.themoviedb.org", "http://8.8.8.8", "", "https://x.com"])
def test_internet_targets(url) -> None:
    assert not is_local(url)


def test_a_configured_proxy_wins_and_local_targets_go_direct(monkeypatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://env-proxy:1")
    net = NetworkCfg(proxy="http://cfg-proxy:3128")
    s = requests.Session()
    apply_proxy(s, net)
    assert s.proxies == {"http": "http://cfg-proxy:3128", "https": "http://cfg-proxy:3128"}
    assert s.merge_environment_settings("https://x.com", {}, None, None, None)["proxies"][
        "https"] == "http://cfg-proxy:3128"  # not the environment's
    local = requests.Session()
    apply_proxy(local, net, "http://192.168.1.20:32400")
    assert local.proxies == {} and local.trust_env is False  # no env proxy either
    keep = requests.Session()
    apply_proxy(keep, NetworkCfg(proxy="http://p:1", proxy_bypass_local=False), "http://plex:32400")
    assert keep.proxies["http"] == "http://p:1"


def test_no_proxy_keeps_requests_defaults(monkeypatch) -> None:
    s = requests.Session()
    apply_proxy(s, NetworkCfg(), "https://api.themoviedb.org")
    assert s.trust_env is True and s.proxies == {}
    assert proxies_for("", "https://x.com") is None
    assert proxies_for("http://p:1", "http://sonarr:8989") == {}
    assert proxies_for("http://p:1", "https://x.com") == {"http": "http://p:1", "https": "http://p:1"}


def test_a_configured_proxy_keeps_the_ca_bundle(monkeypatch, tmp_path) -> None:
    bundle = tmp_path / "ca.pem"
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(bundle))
    s = requests.Session()
    apply_proxy(s, "http://p:1")
    assert s.verify == str(bundle)


def test_clients_take_the_network() -> None:
    lan = PlexClient("http://192.168.1.5:32400", "tok", network=NetworkCfg(proxy="http://p:1"))
    assert lan.session.proxies == {} and lan.session.trust_env is False
    far = SonarrClient("https://sonarr.example.com", "k", network="http://p:1")
    assert far.session.proxies["https"] == "http://p:1"
    assert PlexClient("http://plex:32400", "tok").session.trust_env is True  # no network: as before


def test_marcarr_proxy_is_a_secret_set_in_the_file_or_env(core, monkeypatch, tmp_path) -> None:
    assert "network.proxy" in Config.secret_paths()
    cfg = Config.parse({"network": {"proxy": "http://user:pw@proxy:3128"}})
    assert cfg.masked()["network"]["proxy"] == MASK
    with pytest.raises(ConfigError, match="config.yaml"):
        cfg.merge_update({"network": {"proxy": "http://evil:1"}})
    with pytest.raises(ConfigError, match="config.yaml"):
        Config().merge_update({"network": {"proxy_bypass_local": False}})
    monkeypatch.setenv("MARCARR_PROXY", "http://env:3128")
    assert Config.load(tmp_path / "none.yaml").network.proxy == "http://env:3128"


# -- config files -----------------------------------------------------------------------
class Inner(BaseModel):
    url: str = ""
    token: str = Secret()
    port: int = 1


def _rename(raw: dict) -> dict:
    """v2: "plex_url" at the top moved to plex.url."""
    if "plex_url" in raw:
        raw.setdefault("plex", {})["url"] = raw.pop("plex_url")
    return raw


class FileConfig(ConfigBase):
    READ_ONLY = ("plex.port",)
    ECHOED = ("plex.status",)
    CONFIG_MIGRATIONS: ClassVar = (lambda raw: raw, _rename)
    BACKUPS = 3
    plex: Inner = Field(default_factory=Inner)


def test_save_keeps_timestamped_backups(tmp_path) -> None:
    p = tmp_path / "config.yaml"
    for i in range(6):
        FileConfig.parse({"plex": {"url": f"http://plex{i}"}}).save(p)
    baks = FileConfig().backups(p)
    assert len(baks) == 3  # BACKUPS
    assert yaml.safe_load(baks[-1].read_text())["plex"]["url"] == "http://plex4"
    assert yaml.safe_load(p.read_text())["plex"]["url"] == "http://plex5"
    if sys.platform != "win32":
        assert all(os.stat(b).st_mode & 0o077 == 0 for b in [p, *baks])
    FileConfig.parse({"plex": {"url": "http://plex5"}}).save(p)  # same content
    assert FileConfig().backups(p) == baks  # no new backup for a save that changes nothing


def test_no_backups_when_turned_off(tmp_path) -> None:
    class NoBak(FileConfig):
        BACKUPS = 0

    p = tmp_path / "c.yaml"
    NoBak().save(p)
    NoBak.parse({"plex": {"url": "x"}}).save(p)
    assert NoBak().backups(p) == []


def test_config_version_is_written_and_old_files_migrate(tmp_path) -> None:
    p = tmp_path / "config.yaml"
    p.write_text("plex_url: http://old:32400\nplex:\n  token: tok\n", encoding="utf-8")
    cfg = FileConfig.load(p)
    assert cfg.plex.url == "http://old:32400" and cfg.plex.token == "tok"
    on_disk = yaml.safe_load(p.read_text())
    assert on_disk["config_version"] == 2 and on_disk["plex"]["url"] == "http://old:32400"
    assert "plex_url" not in on_disk
    assert "plex_url" in (tmp_path / "config.yaml.pre-migrate.bak").read_text()
    assert FileConfig().backups(p) == []  # the pre-migrate copy is not a rolling backup
    FileConfig.load(p)  # already current: nothing to do
    assert yaml.safe_load(p.read_text())["config_version"] == 2


def test_a_noop_migration_does_not_rewrite_a_hand_written_file(tmp_path) -> None:
    p = tmp_path / "config.yaml"
    text = "# my notes\nplex:\n  url: http://plex\n"
    p.write_text(text, encoding="utf-8")
    assert FileConfig.load(p).plex.url == "http://plex"
    assert p.read_text(encoding="utf-8") == text


def test_a_file_from_a_newer_version_is_refused(tmp_path) -> None:
    p = tmp_path / "config.yaml"
    p.write_text("config_version: 9\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="newer"):
        FileConfig.load(p)


def test_marcarr_files_carry_a_version(tmp_path) -> None:
    p = tmp_path / "config.yaml"
    Config().save(p)
    assert yaml.safe_load(p.read_text())["config_version"] == Config.config_version() >= 1
    assert "config_version" not in Config().masked()
    assert Config.load(p).dump() == Config().dump()


# -- merge_update: callers and echoes -----------------------------------------------------
def test_read_only_applies_to_http_callers_only() -> None:
    cfg = FileConfig()
    with pytest.raises(ConfigError, match="config.yaml"):
        cfg.merge_update({"plex": {"port": 2}})
    assert cfg.merge_update({"plex": {"port": 1}}).plex.port == 1  # same value back: fine
    assert cfg.merge_update({"plex": {"port": 2}}, caller="local").plex.port == 2


def test_echoed_extras_are_dropped() -> None:
    cfg = FileConfig()
    out = cfg.merge_update({"config_version": 2, "plex": {"status": "connected", "url": "http://p"}})
    assert out.plex.url == "http://p"
    with pytest.raises(ConfigError, match="unknown setting"):
        cfg.merge_update({"plex": {"other": 1}})


def test_extras_sent_back_unchanged_from_the_view_are_ignored() -> None:
    cfg = FileConfig.parse({"plex": {"token": "tok"}})
    view = {**cfg.masked(), "env_locked": ["plex.token"], "plex": {
        **cfg.masked()["plex"], "port": "1 (from config.yaml)", "count": 3}}
    body = {**view, "plex": {**view["plex"], "url": "http://new"}}
    out = cfg.merge_update(body, view=view)
    assert out.plex.url == "http://new" and out.plex.token == "tok" and out.plex.port == 1
    with pytest.raises(ConfigError, match="unknown setting"):
        cfg.merge_update({**body, "env_locked": ["x"]}, view=view)  # changed: still refused
    with pytest.raises(ConfigError, match="config.yaml"):
        cfg.merge_update({"plex": {"port": 5}}, view=view)


def test_the_settings_page_can_send_back_what_it_got(client, core) -> None:
    shown = client.get("/api/v1/settings").json()
    shown["general"] = {**shown.get("general", {})}
    r = client.put("/api/v1/settings", json={**shown, "places": [{"name": "Hall"}]})
    assert r.status_code == 200, r.text
    assert client.put("/api/v1/settings", json={"server": {"data_dir": "/elsewhere"}}
                      ).status_code == 400
    assert client.put("/api/v1/settings", json={"faces": {"models": {"x": 1}}}).status_code == 200


# -- database and client ------------------------------------------------------------------
def test_execute_returns_the_rowcount(tmp_path) -> None:
    db = Database(tmp_path / "x.db", ["CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT);"])
    assert db.execute("INSERT INTO t (v) VALUES (?)", ("a",)) == 1
    db.execute("INSERT INTO t (v) VALUES ('b')")
    assert db.execute("UPDATE t SET v = 'c'") == 2
    assert db.execute("DELETE FROM t WHERE v = 'zzz'") == 0
    db.close()


def test_client_on_a_testclient_session_does_not_warn(core) -> None:
    http = TestClient(api.create_app(core))
    c = MarcarrClient(str(http.base_url), session=http, max_retries=0)  # type: ignore[arg-type]
    assert c.max_retries == 0 and MarcarrClient.max_retries == 2
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert c.status()["setup_done"] is True

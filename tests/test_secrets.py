"""Secrets: masked in settings, kept on a masked round trip, never persisted from the
environment, never sent to a new address, scrubbed from logs and job errors."""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marcarr import config as cfgmod
from marcarr.common import redact
from marcarr.config import Config
from marcarr.core import Core
from marcarr.server import create_app

PLEX = "plex-token-NOT-REAL-123456"
OPENAI = "sk-proj-NOTREAL0123456789abcdef"
TMDB = "tmdb-NOT-REAL-abcdef"


@pytest.fixture()
def secret_core(tmp_path: Path) -> Core:
    cfg = Config.model_validate({
        "server": {"data_dir": str(tmp_path / "data")}, "setup_done": True,
        "plex": {"url": "http://192.168.1.10:32400", "token": PLEX},
        "ai": {"model": "openai/gpt-5-mini", "keys": {"openai": OPENAI}, "base_url": ""},
        "catalogues": {"tmdb_api_key": TMDB}})
    c = Core(cfg, tmp_path / "config.yaml", start_worker=False)
    yield c
    c.close()


@pytest.fixture()
def sclient(secret_core: Core) -> TestClient:
    return TestClient(create_app(secret_core))


def test_settings_never_return_secrets(sclient: TestClient) -> None:
    body = sclient.get("/api/v1/settings").text
    for s in (PLEX, OPENAI, TMDB):
        assert s not in body
    d = json.loads(body)
    assert d["plex"]["token"] == cfgmod.MASK
    assert d["ai"]["keys"] == {"openai": cfgmod.MASK}
    assert d["catalogues"]["tmdb_api_key"] == cfgmod.MASK


def test_masked_round_trip_keeps_secrets(sclient: TestClient, secret_core: Core) -> None:
    d = sclient.get("/api/v1/settings").json()
    d["general"]["theme"] = "light"
    r = sclient.put("/api/v1/settings", json={k: d[k] for k in ("plex", "ai", "general", "catalogues")})
    assert r.status_code == 200, r.text
    assert secret_core.cfg.plex.token == PLEX
    assert secret_core.cfg.ai.keys == {"openai": OPENAI}
    assert secret_core.cfg.catalogues.tmdb_api_key == TMDB
    assert secret_core.cfg.general.theme == "light"


def test_merge_update_mask_rules() -> None:
    cur = Config.model_validate({"plex": {"token": PLEX}, "ai": {"keys": {"openai": OPENAI, "claude": "x" * 10}}})
    new = cur.merge_update({"plex": {"token": cfgmod.MASK},
                            "ai": {"keys": {"openai": cfgmod.MASK, "claude": "", "google": "g" * 10}}})
    assert new.plex.token == PLEX
    assert new.ai.keys == {"openai": OPENAI, "google": "g" * 10}
    assert cur.merge_update({"plex": {"token": "new-token-123"}}).plex.token == "new-token-123"


def test_new_plex_address_needs_the_token_again(sclient: TestClient, secret_core: Core) -> None:
    r = sclient.put("/api/v1/settings", json={"plex": {"url": "http://evil.example:32400",
                                                       "token": cfgmod.MASK}})
    assert r.status_code == 400
    assert "plex.token" in r.json()["detail"]
    r = sclient.put("/api/v1/settings", json={"plex": {"url": "http://evil.example:32400"}})
    assert r.status_code == 400
    assert secret_core.cfg.plex.url == "http://192.168.1.10:32400"
    # the same server written differently is not a new address
    ok = sclient.put("/api/v1/settings", json={"plex": {"url": "http://192.168.1.10:32400/",
                                                        "token": cfgmod.MASK}})
    assert ok.status_code == 200
    # a new address with its token typed in is fine
    ok = sclient.put("/api/v1/settings", json={"plex": {"url": "http://192.168.1.11:32400",
                                                        "token": "another-token-1"}})
    assert ok.status_code == 200


def test_new_ai_base_url_needs_the_key_again() -> None:
    cur = Config.model_validate({"ai": {"base_url": "http://127.0.0.1:1234/v1", "api_key": "k" * 12}})
    with pytest.raises(cfgmod.ConfigError):
        cur.merge_update({"ai": {"base_url": "https://evil.example/v1"}})
    assert cur.merge_update({"ai": {"base_url": "https://x.example/v1", "api_key": ""}}).ai.api_key == ""


def test_plex_test_never_sends_the_saved_token_elsewhere(sclient: TestClient, monkeypatch) -> None:
    import marcarr.routes.system as system

    sent: list[tuple[str, str]] = []

    class Fake:
        def __init__(self, url: str, token: str, timeout: float = 10, **kw):
            sent.append((url, token))

        def identity(self):
            return {"friendlyName": "x"}

        def sections(self):
            return []

    monkeypatch.setattr(system, "PlexClient", Fake)
    r = sclient.post("/api/v1/settings/plex/test", json={"url": "http://evil.example:32400"}).json()
    assert r["ok"] is False and "token" in r["error"]
    assert sent == []
    sclient.post("/api/v1/settings/plex/test", json={"url": "http://192.168.1.10:32400", "token": cfgmod.MASK})
    assert sent == [("http://192.168.1.10:32400", PLEX)]


def test_env_secrets_are_not_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MARCARR_AI_API_KEY", OPENAI)
    monkeypatch.setenv("MARCARR_PLEX_TOKEN", PLEX)
    path = tmp_path / "config.yaml"
    path.write_text("ai:\n  model: openai/gpt-5-mini\n", encoding="utf-8")
    cfg = cfgmod.load(path)
    cfg.server.data_dir = str(tmp_path / "data")
    c = Core(cfg, path, start_worker=False)  # files the env key under "openai" and saves
    try:
        assert c.cfg.ai.keys.get("openai") == OPENAI  # in memory it works
        text = path.read_text(encoding="utf-8")
        assert OPENAI not in text and PLEX not in text
        c.save_config(c.cfg.merge_update({"general": {"theme": "light"}}))
        assert OPENAI not in path.read_text(encoding="utf-8")
    finally:
        c.close()


def test_env_secret_already_in_the_file_is_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MARCARR_AI_API_KEY", OPENAI)
    path = tmp_path / "config.yaml"
    path.write_text(f"ai:\n  model: openai/gpt-5-mini\n  keys:\n    openai: {OPENAI}\n    claude: own-claude-key\n",
                    encoding="utf-8")
    cfgmod.load(path).save(path)
    text = path.read_text(encoding="utf-8")
    assert OPENAI not in text and "own-claude-key" in text


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_config_is_private(secret_core: Core, tmp_path: Path) -> None:
    secret_core.save_config(secret_core.cfg)
    assert (os.stat(tmp_path / "config.yaml").st_mode & 0o777) == 0o600


def test_scrub_masks_registered_and_lookalike_secrets(secret_core: Core) -> None:
    text = (f"Plex said no for {PLEX}; openai {OPENAI}; url http://x/?X-Plex-Token=abcdef123456&a=1 "
            "Authorization: Bearer abcdefghijklmnop1234 key mk_abcdefghijklmnopqrstuvwxyz")
    out = redact.scrub(text)
    for s in (PLEX, OPENAI, "abcdef123456", "abcdefghijklmnop1234", "mk_abcdefghijklmnopqrstuvwxyz"):
        assert s not in out
    assert "X-Plex-Token=••••" in out


def test_log_records_and_tracebacks_are_scrubbed(secret_core: Core) -> None:
    import io

    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    h.addFilter(redact.RedactFilter())
    lg = logging.getLogger("marcarr.test-redact")
    lg.addHandler(h)
    try:
        lg.warning("token %s", PLEX)
        try:
            raise RuntimeError(f"bad key {OPENAI}")
        except RuntimeError:
            lg.exception("failed")
    finally:
        lg.removeHandler(h)
    out = buf.getvalue()
    assert PLEX not in out and OPENAI not in out
    assert "RuntimeError" in out


def test_failed_job_message_is_scrubbed(secret_core: Core) -> None:
    def boom(_payload, _ctx):
        raise RuntimeError(f"provider rejected {OPENAI}")

    secret_core.worker.handlers["boom"] = boom
    job = secret_core.worker.submit("boom", "boom", {})
    secret_core.worker.run_pending(secret_core.jobs.lane_of("boom") if hasattr(secret_core.jobs, "lane_of") else "light")
    msg = secret_core.jobs.get(job["id"])["message"]
    assert OPENAI not in msg and "••••" in msg

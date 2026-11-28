"""Marcarr's settings: what the web page sees and what a save keeps."""

from __future__ import annotations

import pytest
import yaml

from marcarr.common.config import MASK
from marcarr.common.errors import ConfigError
from marcarr.config import STEPS, Config


def _cfg(tmp_path) -> Config:
    return Config.parse({
        "server": {"data_dir": str(tmp_path / "data")},
        "plex": {"url": "http://plex:32400", "token": "plex-secret"},
        "ai": {"api_key": "sk-main", "keys": {"openai": "sk-o", "claude": "sk-c", "google": ""}},
        "catalogues": {"tmdb_api_key": "tmdb-secret"},
    })


def test_masked_hides_every_set_secret(tmp_path) -> None:
    m = _cfg(tmp_path).masked()
    assert m["plex"]["token"] == MASK and m["plex"]["url"] == "http://plex:32400"
    assert m["ai"]["api_key"] == MASK
    assert m["catalogues"]["tmdb_api_key"] == MASK
    # per-provider keys: set ones masked, empty ones left out
    assert m["ai"]["keys"] == {"openai": MASK, "claude": MASK}
    assert "plex-secret" not in repr(m) and "sk-o" not in repr(m)
    assert Config().masked()["plex"]["token"] == ""


def test_masked_payload_round_trips_without_losing_secrets(tmp_path) -> None:
    cfg = _cfg(tmp_path)
    back = cfg.merge_update(cfg.masked())
    assert back.plex.token == "plex-secret" and back.ai.api_key == "sk-main"
    assert {k: v for k, v in back.ai.keys.items() if v} == {"openai": "sk-o", "claude": "sk-c"}
    assert back.catalogues.tmdb_api_key == "tmdb-secret"


def test_secret_maps_keep_set_and_remove(tmp_path) -> None:
    cfg = _cfg(tmp_path)
    out = cfg.merge_update({"ai": {"keys": {"openai": MASK, "claude": "", "google": " sk-g "}}})
    assert out.ai.keys == {"openai": "sk-o", "google": "sk-g"}
    # keys not named in the payload stay
    assert cfg.merge_update({"ai": {"keys": {"google": "sk-g"}}}).ai.keys["claude"] == "sk-c"


def test_a_partial_update_leaves_other_sections(tmp_path) -> None:
    cfg = _cfg(tmp_path)
    out = cfg.merge_update({"plex": {"libraries": ["1"]}})
    assert out.plex.libraries == ["1"] and out.plex.token == "plex-secret"
    assert out.plex.url == "http://plex:32400"
    # a new server address needs its token typed again (test_secrets.py has the rest)
    with pytest.raises(ConfigError, match="plex.token"):
        cfg.merge_update({"plex": {"url": "http://other:32400"}})
    out = cfg.merge_update({"plex": {"url": "http://other:32400", "token": "other-secret"}})
    assert out.plex.url == "http://other:32400" and out.plex.token == "other-secret"
    assert out.ai.api_key == "sk-main"
    assert cfg.plex.url == "http://plex:32400"  # the original is not changed


def test_analysis_steps_are_replaced_whole_and_normalised(tmp_path) -> None:
    out = _cfg(tmp_path).merge_update({"analysis": {"steps": {"faces": False}}})
    assert set(out.analysis.steps) == set(STEPS)
    assert out.analysis.steps["faces"] is False and out.analysis.steps["tags"] is True


@pytest.mark.parametrize("field", ["server.data_dir", "server.port", "ffmpeg.binary"])
def test_read_only_fields_are_refused_over_http(tmp_path, field) -> None:
    cfg = _cfg(tmp_path)
    section, leaf = field.split(".")
    same = cfg.merge_update({section: {leaf: getattr(getattr(cfg, section), leaf)}})
    assert same.dump() == cfg.dump()  # sending the current value back is fine
    with pytest.raises(ConfigError, match="config.yaml"):
        cfg.merge_update({section: {leaf: 1234 if leaf == "port" else "/elsewhere"}})


def test_unknown_settings_are_refused(tmp_path) -> None:
    with pytest.raises(ConfigError, match="unknown setting"):
        _cfg(tmp_path).merge_update({"plex": {"tokn": "x"}})
    with pytest.raises(ConfigError, match="unknown setting"):
        _cfg(tmp_path).merge_update({"nope": {}})


def test_env_values_win_and_are_not_written(tmp_path, monkeypatch) -> None:
    path = tmp_path / "config.yaml"
    _cfg(tmp_path).save(path)
    monkeypatch.setenv("MARCARR_PLEX_TOKEN", "from-env")
    secret = tmp_path / "tmdb.txt"
    secret.write_text("from-file\n", encoding="utf-8")
    monkeypatch.setenv("MARCARR_TMDB_API_KEY_FILE", str(secret))
    cfg = Config.load(path)
    assert cfg.plex.token == "from-env" and cfg.catalogues.tmdb_api_key == "from-file"
    cfg.merge_update({"plex": {"url": "http://new:32400", "token": "typed-again"}}).save(path)
    on_disk = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert on_disk["plex"]["token"] == "plex-secret"
    assert on_disk["catalogues"]["tmdb_api_key"] == "tmdb-secret"
    assert on_disk["plex"]["url"] == "http://new:32400"
    assert not list(tmp_path.glob("*.tmp"))

"""ConfigBase for other apps: a corrupt file, unknown keys, partial and minimal saves,
diffs and per-job overrides."""

from __future__ import annotations

import logging

import pytest
import yaml
from pydantic import BaseModel, Field

from marcarr.common.config import ConfigBase, Secret
from marcarr.common.errors import ConfigError


class Plex(BaseModel):
    url: str = "http://plex:32400"
    token: str = Secret()


class Dub(BaseModel):
    voices: int = 2
    speed: float = 1.0
    langs: list[str] = Field(default_factory=lambda: ["es"])


class Cfg(ConfigBase):
    ENV_FIELDS = {"TESTAPP_PLEX_TOKEN": "plex.token"}
    plex: Plex = Field(default_factory=Plex)
    dub: Dub = Field(default_factory=Dub)


class Tolerant(Cfg):
    ON_BAD_FILE = "reset"


class Keeper(Cfg):
    KEEP_UNKNOWN = True


def _write(p, data):
    p.write_text(yaml.safe_dump(data) if not isinstance(data, str) else data, encoding="utf-8")


# -- a file that cannot be read --------------------------------------------------------
def test_a_corrupt_file_is_refused_by_default(tmp_path):
    p = tmp_path / "config.yaml"
    _write(p, "plex: [unclosed")
    with pytest.raises(ConfigError, match="invalid YAML"):
        Cfg.load(p)


def test_a_corrupt_file_is_kept_and_defaults_load(tmp_path, caplog):
    p = tmp_path / "config.yaml"
    _write(p, "plex: [unclosed")
    with caplog.at_level(logging.WARNING, "marcarr.common.config"):
        cfg = Tolerant.load(p)
    assert cfg.dub.voices == 2 and cfg.load_warnings
    kept = list(tmp_path.glob("config.yaml.corrupt-*.bak"))
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8") == "plex: [unclosed"
    assert "corrupt" in caplog.text
    assert p.read_text(encoding="utf-8") == "plex: [unclosed"  # untouched until a save
    cfg.save(p)
    assert yaml.safe_load(p.read_text(encoding="utf-8"))["dub"]["voices"] == 2
    assert cfg.backups(p) and all(".corrupt-" not in b.name for b in cfg.backups(p))
    assert list(tmp_path.glob("config.yaml.corrupt-*.bak")) == kept  # never rotated away


def test_a_non_mapping_file_is_reset_too(tmp_path):
    p = tmp_path / "config.yaml"
    _write(p, "- just\n- a list\n")
    cfg = Cfg.load(p, on_bad_file="reset")
    assert cfg.plex.url == "http://plex:32400" and cfg.load_warnings


def test_invalid_values_are_dropped_one_by_one(tmp_path):
    p = tmp_path / "config.yaml"
    _write(p, {"plex": {"url": "http://mine:1"}, "dub": {"voices": "many", "speed": 1.5,
                                                         "langs": "notalist"}})
    with pytest.raises(ConfigError):
        Cfg.load(p)
    cfg = Tolerant.load(p)
    assert cfg.plex.url == "http://mine:1" and cfg.dub.speed == 1.5  # the good ones stay
    assert cfg.dub.voices == 2 and cfg.dub.langs == ["es"]
    assert sorted(w.split(":")[0] for w in cfg.load_warnings) == ["dub.langs", "dub.voices"]
    assert not list(tmp_path.glob("*.corrupt-*"))  # nothing needed resetting whole


def test_a_good_file_has_no_warnings(tmp_path):
    p = tmp_path / "config.yaml"
    _write(p, {"dub": {"voices": 3}})
    cfg = Tolerant.load(p)
    assert cfg.load_warnings == [] and cfg.dub.voices == 3


# -- unknown keys ----------------------------------------------------------------------
def test_unknown_keys_are_dropped_unless_kept(tmp_path):
    p = tmp_path / "config.yaml"
    data = {"plex": {"url": "http://p:1", "future_opt": True}, "newsection": {"a": 1},
            "dub": {"voices": 4}}
    _write(p, data)
    Cfg.load(p).save(p)
    assert "newsection" not in yaml.safe_load(p.read_text(encoding="utf-8"))
    _write(p, data)
    cfg = Keeper.load(p)
    assert not hasattr(cfg, "newsection")
    cfg = cfg.merge_update({"dub": {"voices": 5}}, caller="local")
    cfg.save(p)
    saved = yaml.safe_load(p.read_text(encoding="utf-8"))
    assert saved["newsection"] == {"a": 1} and saved["plex"]["future_opt"] is True
    assert saved["dub"]["voices"] == 5


def test_kept_unknown_keys_are_still_refused_from_the_settings_api(tmp_path):
    p = tmp_path / "config.yaml"
    _write(p, {"newsection": {"a": 1}})
    cfg = Keeper.load(p)
    with pytest.raises(ConfigError, match="unknown setting"):
        cfg.merge_update({"newsection": {"a": 2}})


# -- partial, minimal and diff ---------------------------------------------------------
def test_save_only_some_paths_keeps_the_rest_of_the_file(tmp_path):
    p = tmp_path / "config.yaml"
    mine = Cfg.load(p)
    mine.save(p)
    other = Cfg.load(p).merge_update({"plex": {"url": "http://elsewhere:2"}}, caller="local")
    other.save(p)  # another process changed plex
    mine = mine.merge_update({"dub": {"voices": 7}}, caller="local")
    mine.save(p, only=["dub.voices"])
    saved = yaml.safe_load(p.read_text(encoding="utf-8"))
    assert saved["dub"]["voices"] == 7 and saved["plex"]["url"] == "http://elsewhere:2"
    mine.save(p, only=["dub"])
    with pytest.raises(ConfigError, match="unknown setting"):
        mine.save(p, only=["dub.nope"])


def test_minimal_save_writes_only_changes(tmp_path, monkeypatch):
    p = tmp_path / "config.yaml"
    cfg = Cfg.parse({"dub": {"voices": 3}})
    cfg.save(p, minimal=True)
    assert yaml.safe_load(p.read_text(encoding="utf-8")) == {"dub": {"voices": 3}}
    monkeypatch.setenv("TESTAPP_PLEX_TOKEN", "from-env-secret")
    Cfg.load(p).save(p, minimal=True)  # the env token is not written
    assert "from-env-secret" not in p.read_text(encoding="utf-8")


def test_diff():
    a = Cfg.parse({})
    b = a.merge_update({"dub": {"voices": 3, "langs": ["es", "fr"]}}, caller="local")
    assert a.diff(b) == {"dub.langs": (["es"], ["es", "fr"]), "dub.voices": (2, 3)}
    assert a.diff(a) == {}


# -- per-job overrides -----------------------------------------------------------------
def test_with_overrides_is_a_validated_copy(tmp_path):
    cfg = Cfg.parse({})
    job = cfg.with_overrides({"dub.voices": 5, "plex": {"url": "http://x:1", "token": ""}})
    assert job.dub.voices == 5 and job.plex.url == "http://x:1"
    assert cfg.dub.voices == 2  # the original is untouched
    with pytest.raises(ConfigError):
        cfg.with_overrides({"dub.voices": "lots"})
    with pytest.raises(ConfigError, match="unknown setting"):
        cfg.with_overrides({"dub.nope": 1})

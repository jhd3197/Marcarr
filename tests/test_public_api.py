"""marcarr.api is a promise: these names, and the shape of what they take, only change
with a new API_VERSION. A failure here means a change breaks embedding apps."""

from __future__ import annotations

import inspect
import subprocess
import sys

from fastapi.testclient import TestClient

from marcarr import api

PUBLIC = {
    "ANALYSIS_FORMAT", "API_VERSION", "MASK", "STEPS", "ClientError", "Config", "ConfigError",
    "Core", "JobCancelled", "MarcarrError", "NotFoundError", "Views", "__version__", "cast",
    "create_app", "default_path", "index", "label", "load_config", "make_core", "merge_update",
    "save", "signals", "subs", "tagger", "vocab",
}

# functions of the helper modules that embedding apps use (FansCut's scenes tests patch
# label.read/label.look and tagger.text_pass)
MODULE_FUNCS = {
    "vocab": {"load", "families", "content_tags", "cut_tags", "use_custom", "custom_tags", "get",
              "family", "find", "taken", "is_smart", "name", "public"},
    "index": {"group_scenes", "dialogue", "build", "lines_of", "snap", "quiet_start", "quiet_end"},
    "cast": {"from_plex", "from_tmdb", "fetch_plex", "fetch_tmdb", "match_person", "resolve_people"},
    "tagger": {"text_pass", "look", "windows", "merge", "sweep_candidates"},
    "label": {"read", "look", "merge", "tag_list", "keyword_tags"},
    "signals": {"frames", "levels", "measure", "label"},
}


def test_the_public_names_are_pinned():
    assert set(api.__all__) == PUBLIC
    for name in PUBLIC:
        assert getattr(api, name) is not None, name
    assert api.API_VERSION == 1
    assert api.ANALYSIS_FORMAT == "marcarr-analysis/1"
    assert api.STEPS == ("shots", "subtitles", "scenes", "signals", "cast", "faces", "tags")


def test_helper_modules_keep_their_functions():
    for mod, funcs in MODULE_FUNCS.items():
        m = getattr(api, mod)
        missing = {f for f in funcs if not callable(getattr(m, f, None))}
        assert not missing, (mod, missing)


def test_signatures_that_callers_rely_on():
    def params(fn):
        return list(inspect.signature(fn).parameters)

    assert params(api.make_core) == ["cfg", "cfg_path", "start_worker"]
    assert params(api.Core.__init__)[:3] == ["self", "cfg", "cfg_path"]
    assert "start_worker" in params(api.Core.__init__)
    assert params(api.create_app)[0] == "core"
    assert params(api.Views.__init__)[:2] == ["self", "core"]
    assert params(api.merge_update)[:2] == ["current", "incoming"]  # keyword-only may follow
    for name in ("close", "save_config", "forget_caps"):
        assert callable(getattr(api.Core, name)), name


def test_embedding_a_marcarr(tmp_path):
    core = api.make_core({"server": {"data_dir": str(tmp_path / "m")}, "setup_done": True})
    try:
        assert isinstance(core.cfg, api.Config) and core.cfg_path == tmp_path / "m" / "config.yaml"
        http = TestClient(api.create_app(core))
        assert http.get("/api/v1/status").json()["version"] == api.__version__
        assert http.get("/api/v1/tags/vocabulary").status_code == 200
        assert api.Views(core) is not None
        assert core.worker.alive() is False  # no threads unless asked
    finally:
        core.close()


def test_label_and_signals_load_on_first_use():
    code = ("import sys, marcarr.api as a; assert 'marcarr.stages.signals' not in sys.modules;"
            " a.label; assert 'marcarr.stages.signals' in sys.modules; print('ok')")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr

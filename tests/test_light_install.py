"""A plain `pip install marcarr` (without [analysis]) must import the shared parts.

Each check runs in a fresh interpreter whose import system refuses the analysis libraries,
as if they were not installed.
"""

from __future__ import annotations

import subprocess
import sys
import textwrap

import pytest

HEAVY = ("numpy", "PIL", "prompture", "cv2")

BLOCKER = textwrap.dedent(f"""
    import importlib.abc, sys
    class _NoHeavy(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if name.split(".")[0] in {HEAVY!r}:
                raise ModuleNotFoundError(f"No module named {{name!r}}", name=name)
            return None
    sys.meta_path.insert(0, _NoHeavy())
    for mod in {HEAVY!r}:
        sys.modules.pop(mod, None)
""")

# Modules that must import without the analysis extra.
LIGHT = [
    "marcarr",
    "marcarr.config",
    "marcarr.db",
    "marcarr.jobs",
    "marcarr.errors",
    "marcarr.clients.base",
    "marcarr.clients.plex",
    "marcarr.deps",
    "marcarr.cli",
    "marcarr.api",
    "marcarr.client",
    "marcarr.common",
    "marcarr.common.errors",
    "marcarr.common.db",
    "marcarr.common.jobs",
    "marcarr.common.config",
    "marcarr.common.fileio",
    "marcarr.common.net",
    "marcarr.common.logs",
    "marcarr.common.clients",
    "marcarr.common.clients.plex",
    "marcarr.common.clients.sonarr",
    "marcarr.common.clients.radarr",
]


def _run(code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-c", BLOCKER + textwrap.dedent(code)],
                          capture_output=True, text=True, timeout=120)


@pytest.mark.parametrize("module", LIGHT)
def test_imports_without_analysis_deps(module):
    r = _run(f"""
        import importlib, sys
        importlib.import_module({module!r})
        loaded = sorted(m for m in sys.modules if m.split(".")[0] in {HEAVY!r})
        assert not loaded, loaded
    """)
    assert r.returncode == 0, r.stderr


def test_blocker_works():
    r = _run("import numpy")
    assert r.returncode != 0


@pytest.mark.parametrize("cmd", ["serve", "analyse"])
def test_commands_say_what_to_install(cmd, tmp_path):
    args = ["--config", str(tmp_path / "config.yaml"), cmd] + (["x.mkv"] if cmd == "analyse" else [])
    r = _run(f"""
        import sys
        from marcarr.cli import main
        sys.exit(main({args!r}))
    """)
    assert r.returncode == 2, r.stderr
    assert 'pip install "marcarr[analysis]"' in r.stderr
    assert "numpy" in r.stderr and "prompture" in r.stderr
    assert not (tmp_path / "config.yaml").exists()  # stopped before touching anything


def test_full_install_has_analysis():
    from marcarr.deps import missing_analysis

    assert missing_analysis() == []

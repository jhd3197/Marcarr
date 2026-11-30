"""Path joining for the release pipeline must not produce ././ segments."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "standalone" / "normalize-path.py"


def _run(*args: str) -> str:
    return subprocess.check_output([sys.executable, str(SCRIPT), *args], text=True).strip()


def test_dot_ui_package_dir_does_not_produce_dot_segments() -> None:
    # Doblarr: project_dir="." and ui_package_dir="." used to yield
    # ././package-lock.json, which setup-node rejects.
    assert _run("join", ".", ".", "package-lock.json") == "package-lock.json"
    assert _run("join", "./", ".", "package-lock.json") == "package-lock.json"
    assert _run("normalize", "././package-lock.json") == "package-lock.json"


def test_joins_under_a_subdirectory() -> None:
    assert (
        _run("join", "tests/fixtures/release-app", ".", "package-lock.json")
        == "tests/fixtures/release-app/package-lock.json"
    )
    assert _run("join", "tests/fixtures/release-app", "web") == "tests/fixtures/release-app/web"
    assert _run("join", ".", "doblarr/ui") == "doblarr/ui"


def test_empty_and_dot_collapse() -> None:
    assert _run("join", ".", ".") == "."
    assert _run("normalize", ".") == ""
    assert _run("normalize", "") == ""
    assert _run("join", "/abs", ".", "x") == "/abs/x"

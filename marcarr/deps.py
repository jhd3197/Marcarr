"""Optional dependencies: what `marcarr[analysis]` adds, and a clear stop without it."""

from __future__ import annotations

import importlib.util

# import name -> the requirement that provides it
ANALYSIS = {"numpy": "numpy", "PIL": "pillow", "prompture": "prompture[media,openai]"}

INSTALL_HINT = 'pip install "marcarr[analysis]"   (or "marcarr[all]" for faces and MCP too)'


class MissingDependencies(RuntimeError):
    """The command needs `marcarr[analysis]`, and some of it is not installed."""


def missing_analysis() -> list[str]:
    """The analysis requirements that are not importable, in the order of ANALYSIS."""
    out = []
    for mod, req in ANALYSIS.items():
        try:
            found = importlib.util.find_spec(mod) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            out.append(req)
    return out


def require_analysis(what: str = "this command") -> None:
    missing = missing_analysis()
    if missing:
        raise MissingDependencies(
            f"{what} needs Marcarr's analysis libraries, and these are not installed: "
            f"{', '.join(missing)}.\nInstall them with: {INSTALL_HINT}"
        )

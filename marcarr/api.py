"""The stable surface for running Marcarr inside another program (FansCut's tests,
an embedding app). Import from here, not from Marcarr's internal modules: these
names keep working across minor versions, and a change to them is a breaking one.

    from marcarr import api

    core = api.make_core({"server": {"data_dir": "data/marcarr"}, "setup_done": True})
    app = api.create_app(core)        # the FastAPI app: /api/v1 and the web UI
    view = api.Views(core)            # rows -> the shapes the API returns
    api.vocab.public()                # the tag list
    core.close()

This module imports with a plain ``pip install marcarr``. ``label`` and ``signals``
need ``marcarr[analysis]`` (numpy) and load on first use. Shared infrastructure
(database, jobs, config base, Plex and *arr clients) is in ``marcarr.common``; to
talk to a running Marcarr over HTTP use ``marcarr.client``.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

from . import __version__
from .common.errors import ClientError, ConfigError, JobCancelled, MarcarrError, NotFoundError
from .config import MASK, STEPS, Config, default_path, merge_update, save
from .config import load as load_config
from .core import Core
from .server import create_app
from .stages import cast, index, subs, tagger, vocab
from .views import Views

if TYPE_CHECKING:
    from .stages import label, signals

API_VERSION = 1
"""Bumped when a name here changes in a way that breaks callers."""

ANALYSIS_FORMAT = "marcarr-analysis/1"
"""The "format" of GET /api/v1/videos/{id}/analysis."""

_LAZY = {"label", "signals"}  # need numpy: loaded on first use


def __getattr__(name: str) -> ModuleType:
    if name in _LAZY:
        mod = importlib.import_module(f"{__package__}.stages.{name}")
        globals()[name] = mod
        return mod
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def make_core(cfg: Config | dict[str, Any] | None = None, cfg_path: Path | str | None = None,
              *, start_worker: bool = False) -> Core:
    """A Core from a Config or a dict of settings (validated). The worker does not
    start unless asked: run jobs with ``core.worker.run_pending()``. Close it with
    ``core.close()``."""
    if not isinstance(cfg, Config):
        cfg = Config.parse(cfg or {})
    path = Path(cfg_path) if cfg_path else cfg.data_dir / "config.yaml"
    return Core(cfg, path, start_worker=start_worker)


__all__ = [
    "ANALYSIS_FORMAT",
    "API_VERSION",
    "MASK",
    "STEPS",
    "ClientError",
    "Config",
    "ConfigError",
    "Core",
    "JobCancelled",
    "MarcarrError",
    "NotFoundError",
    "Views",
    "__version__",
    "cast",
    "create_app",
    "default_path",
    "index",
    "label",
    "load_config",
    "make_core",
    "merge_update",
    "save",
    "signals",
    "subs",
    "tagger",
    "vocab",
]

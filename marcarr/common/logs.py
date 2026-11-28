"""Logging: readable lines on stderr and in a rotating file under the data folder."""

from __future__ import annotations

import logging
import logging.handlers
import os
from pathlib import Path

from .redact import RedactFilter

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def level_from_env(var: str, default: int = logging.INFO) -> int:
    """A level from an environment variable such as MARCARR_LOG_LEVEL ("DEBUG"...)."""
    name = os.environ.get(var, "").strip().upper()
    return getattr(logging, name) if name in LEVELS else default


def setup(data_dir: Path | str | None, name: str = "marcarr", *, verbose: bool = False,
          max_bytes: int = 5_000_000, backups: int = 3) -> None:
    """Console logging, plus <data_dir>/<name>.log (rotating) when data_dir is given.
    Both scrub registered secrets (see redact.py).

    Calling it again adds nothing twice, so tests and re-entrant CLIs are safe."""
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else level_from_env(f"{name.upper()}_LOG_LEVEL"))
    fmt = logging.Formatter(FORMAT)
    tag = f"_{name}_log"
    if not any(getattr(h, tag, "") == "console" for h in root.handlers):
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        console.addFilter(RedactFilter())
        setattr(console, tag, "console")
        root.addHandler(console)
    if data_dir is None or any(getattr(h, tag, "") == "file" for h in root.handlers):
        return
    folder = Path(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    fh = logging.handlers.RotatingFileHandler(folder / f"{name}.log", maxBytes=max_bytes,
                                              backupCount=backups, encoding="utf-8")
    fh.setFormatter(fmt)
    fh.addFilter(RedactFilter())
    setattr(fh, tag, "file")
    root.addHandler(fh)

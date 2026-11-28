"""Lower the OS priority of analysis subprocesses (ffmpeg) during a backfill.

A context variable, off unless a backfill job turns it on. `install()` wraps
`subprocess.Popen` and `subprocess.run` once at start so Prompture's ffmpeg
calls are included, not only Marcarr's own. User-triggered analysis on another
thread is untouched: the flag is per-task.
"""

from __future__ import annotations

import contextlib
import contextvars
import os
import subprocess
import sys
from collections.abc import Iterator
from typing import Any

LOW = contextvars.ContextVar("marcarr_low_priority", default=False)

# Windows: documented constant, so this module imports on Linux too.
BELOW_NORMAL_PRIORITY_CLASS = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000)

_installed = False
_OrigPopen = subprocess.Popen
_orig_run = subprocess.run


def prefer_low(on: bool = True) -> contextlib.AbstractContextManager[None]:
    """Run the body with (or without) low child-process priority."""
    @contextlib.contextmanager
    def _cm() -> Iterator[None]:
        token = LOW.set(bool(on))
        try:
            yield
        finally:
            LOW.reset(token)
    return _cm()


def kwargs(existing: dict[str, Any] | None = None) -> dict[str, Any]:
    """Extra Popen/run kwargs when a backfill asked for low priority."""
    if not LOW.get():
        return {}
    have = existing or {}
    if sys.platform == "win32":
        flags = int(have.get("creationflags") or 0) | int(BELOW_NORMAL_PRIORITY_CLASS)
        return {"creationflags": flags}

    prev = have.get("preexec_fn")

    def _nice() -> None:
        if callable(prev):
            prev()
        try:
            os.nice(10)
        except OSError:
            pass

    return {"preexec_fn": _nice}


def _popen(*args: Any, **kw: Any) -> Any:
    kw.update(kwargs(kw))
    return _OrigPopen(*args, **kw)


def _run(*args: Any, **kw: Any) -> Any:
    kw.update(kwargs(kw))
    return _orig_run(*args, **kw)


def install() -> None:
    """Wrap subprocess.Popen and subprocess.run. Safe to call more than once."""
    global _installed
    if _installed:
        return
    subprocess.Popen = _popen  # type: ignore[misc, assignment]
    subprocess.run = _run
    _installed = True

"""Logging: readable lines on stderr and in a rotating file, uvicorn folded in, and a
live stream of log lines for a web page.

    logs.setup(data_dir, "myapp")                    # console + <data_dir>/myapp.log
    logs.setup(None, "myapp", path=cfg.log_file)     # or a file of your choosing
    logs.setup(data_dir, "myapp", uvicorn=True)      # with uvicorn.run(..., log_config=None)
    stop = logs.subscribe(lambda line: bus.publish("log", line))   # a live log page
    logs.recent(100)                                 # the last lines, for a page opened late

The level is, first match wins: verbose=True (DEBUG), level=, <NAME>_LOG_LEVEL,
LOG_LEVEL, INFO. Every handler here scrubs registered secrets and anything that looks
like a key (see redact.py), so ``?api_key=`` in an access line never reaches a file or a
subscriber.
"""

from __future__ import annotations

import collections
import contextlib
import datetime as _dt
import logging
import logging.handlers
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .redact import RedactFilter
from .redact import set_mask as set_redact_mask

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
ALIASES = {"WARN": "WARNING", "FATAL": "CRITICAL", "CRIT": "CRITICAL", "ERR": "ERROR"}
ParseLevel = Callable[[str], int | None]
UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")
RECENT = 500  # lines kept for recent()

LogLine = dict[str, Any]
Subscriber = Callable[[LogLine], Any]


def parse_level(value: int | str | None, *, parse: ParseLevel | None = None) -> int | None:
    """A logging level from an int or a name (DEBUG, INFO, WARNING, ERROR, CRITICAL).

    WARN, ERR, CRIT and FATAL are accepted as aliases of WARNING, ERROR and CRITICAL.
    `parse` is tried first on the original string (not the alias): return a level to
    use it, or None to fall through to the built-in names. Unknown names yield None."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    raw = str(value).strip()
    if not raw:
        return None
    if parse is not None:
        got = parse(raw)
        if got is not None:
            return int(got)
    key = ALIASES.get(raw.upper(), raw.upper())
    return int(getattr(logging, key)) if key in LEVELS else None


def level_from_env(var: str, default: int = logging.INFO, *,
                   parse: ParseLevel | None = None) -> int:
    """A level from an environment variable such as MARCARR_LOG_LEVEL ("DEBUG"...)."""
    found = parse_level(os.environ.get(var, ""), parse=parse)
    return default if found is None else found


def _as_level(level: int | str | None, parse: ParseLevel | None = None) -> int | None:
    return parse_level(level, parse=parse)


def env_level(name: str = "marcarr", *, parse: ParseLevel | None = None) -> int | None:
    """The level <NAME>_LOG_LEVEL or LOG_LEVEL asks for, or None when neither is set to a
    valid name."""
    for var in (f"{name.upper()}_LOG_LEVEL", "LOG_LEVEL"):
        found = parse_level(os.environ.get(var, ""), parse=parse)
        if found is not None:
            return found
    return None


def resolve_level(name: str = "marcarr", *, verbose: bool = False,
                  level: int | str | None = None, env_wins: bool = False,
                  parse: ParseLevel | None = None) -> int:
    """The level setup() uses: verbose, then `level`, then <NAME>_LOG_LEVEL, then
    LOG_LEVEL, then INFO. With env_wins the environment comes first, so a deployment can
    quiet a --verbose app. `parse` is the optional hook parse_level() uses."""
    if env_wins:
        from_env = env_level(name, parse=parse)
        if from_env is not None:
            return from_env
    if verbose:
        return logging.DEBUG
    given = _as_level(level, parse)
    if given is not None:
        return given
    found = env_level(name, parse=parse)
    return logging.INFO if found is None else found


def setup(data_dir: Path | str | None, name: str = "marcarr", *, verbose: bool = False,
          max_bytes: int = 5_000_000, backups: int = 3, path: Path | str | None = None,
          level: int | str | None = None, uvicorn: bool = False, format: str = FORMAT,
          datefmt: str | None = None, env_wins: bool = False,
          parse_level: ParseLevel | None = None, mask: str | None = None,
          stream: bool = True, replace: bool = False) -> int:
    """Console logging, plus a rotating file: `path` when given, else
    <data_dir>/<name>.log when data_dir is given. Returns the level in use.

    Calling it again adds nothing twice (a new file path replaces the old file
    handler), so tests and re-entrant CLIs are safe. uvicorn=True folds uvicorn's
    loggers into these handlers (see fold_uvicorn). `format` / `datefmt` are the line
    format (logging's %-style; default FORMAT). env_wins=True lets <NAME>_LOG_LEVEL /
    LOG_LEVEL beat verbose=True and level=.

    `parse_level` is tried on every level string (the `level=` argument and the
    environment) before the built-in names; WARN, ERR, CRIT and FATAL are accepted.
    `mask` is the redaction replacement (default ••••; also becomes scrub()'s default).
    `stream=False` skips the live-log handler (subscribe() still adds it if you call it).
    `replace=True` removes existing root handlers first, so a process that already
    configured logging is taken over (the recent() buffer is reset)."""
    root = logging.getLogger()
    lvl = resolve_level(name, verbose=verbose, level=level, env_wins=env_wins,
                        parse=parse_level)
    root.setLevel(lvl)
    fmt = logging.Formatter(format, datefmt)
    tag = f"_{name}_log"
    if mask is not None:
        set_redact_mask(mask)
    if replace:
        for h in list(root.handlers):
            root.removeHandler(h)
            with contextlib.suppress(Exception):
                h.close()
    if not any(getattr(h, tag, "") == "console" for h in root.handlers):
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        console.addFilter(RedactFilter(mask=mask))
        setattr(console, tag, "console")
        root.addHandler(console)
    if stream:
        _stream_handler(mask=mask)  # recent() works from the first line
    if uvicorn:
        fold_uvicorn(lvl)
    file = Path(path) if path else (Path(data_dir) / f"{name}.log" if data_dir else None)
    if file is None:
        return lvl
    for h in [h for h in root.handlers if getattr(h, tag, "") == "file"]:
        if Path(getattr(h, "baseFilename", "")) == file.resolve():
            return lvl
        root.removeHandler(h)
        h.close()
    file.parent.mkdir(parents=True, exist_ok=True)
    fh = logging.handlers.RotatingFileHandler(file, maxBytes=max_bytes,
                                              backupCount=backups, encoding="utf-8")
    fh.setFormatter(fmt)
    fh.addFilter(RedactFilter(mask=mask))
    setattr(fh, tag, "file")
    root.addHandler(fh)
    return lvl


def fold_uvicorn(level: int | None = None) -> None:
    """Send uvicorn's own loggers through the root handlers (same format, the same
    file, scrubbed). Start uvicorn with ``log_config=None`` so it does not set up its
    own. Access lines (one per request, a busy page polls) are kept only at DEBUG."""
    lvl = logging.getLogger().level if level is None else level
    for name in UVICORN_LOGGERS:
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.setLevel(lvl)
        lg.propagate = True
        if not any(isinstance(f, RedactFilter) for f in lg.filters):
            lg.addFilter(RedactFilter())
    logging.getLogger("uvicorn.access").setLevel(
        lvl if lvl <= logging.DEBUG else max(lvl, logging.WARNING))


# -- the live stream -------------------------------------------------------------------
class _StreamHandler(logging.Handler):
    """Hands each record, scrubbed, to the subscribers and to the recent-lines buffer.
    It never logs and never raises: a failing subscriber is dropped."""

    def __init__(self, mask: str | None = None) -> None:
        super().__init__(logging.DEBUG)
        self.addFilter(RedactFilter(mask=mask))
        self.setFormatter(logging.Formatter("%(message)s"))
        self.subs: dict[int, tuple[Subscriber, int]] = {}
        self.recent: collections.deque[LogLine] = collections.deque(maxlen=RECENT)
        self.guard = threading.local()
        self.sub_lock = threading.Lock()
        self.next_id = 0

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(self.guard, "busy", False):
            return  # a subscriber that logs must not feed itself
        self.guard.busy = True
        try:
            line: LogLine = {
                "at": _dt.datetime.fromtimestamp(record.created, _dt.UTC).isoformat(
                    timespec="milliseconds"),
                "level": record.levelname, "logger": record.name,
                "message": self.format(record)}
            if record.levelno >= logging.INFO:
                self.recent.append(line)
            with self.sub_lock:
                subs = list(self.subs.items())
            for sid, (fn, lvl) in subs:
                if record.levelno < lvl:
                    continue
                try:
                    fn(dict(line))
                except Exception:  # noqa: BLE001 - a broken page must not break logging
                    with self.sub_lock:
                        self.subs.pop(sid, None)
        except Exception:  # noqa: BLE001
            pass
        finally:
            self.guard.busy = False


_hub_lock = threading.Lock()


def _stream_handler(mask: str | None = None) -> _StreamHandler:
    root = logging.getLogger()
    with _hub_lock:
        for h in root.handlers:
            if isinstance(h, _StreamHandler):
                return h
        hub = _StreamHandler(mask=mask)
        root.addHandler(hub)
        return hub


def subscribe(callback: Subscriber, level: int | str = logging.INFO) -> Callable[[], None]:
    """Call `callback(line)` for each log record at `level` or above, where line is
    {"at": ISO time (UTC), "level", "logger", "message"} with secrets scrubbed. Returns a
    function that unsubscribes. The callback runs on the logging thread: keep it quick
    (put the line on a queue or an event bus). If it raises it is dropped; if it logs,
    that line is not fed back to it."""
    hub = _stream_handler()
    lvl = _as_level(level) or logging.INFO
    with hub.sub_lock:
        hub.next_id += 1
        sid = hub.next_id
        hub.subs[sid] = (callback, lvl)

    def unsubscribe() -> None:
        with hub.sub_lock:
            hub.subs.pop(sid, None)

    return unsubscribe


def recent(n: int = 100, level: int | str = logging.INFO) -> list[LogLine]:
    """The last `n` lines (INFO and above are kept, the last 500), oldest first."""
    lvl = _as_level(level) or logging.INFO
    lines = [dict(x) for x in _stream_handler().recent if getattr(logging, x["level"], 0) >= lvl]
    return lines[-n:] if n > 0 else []


def clear_recent() -> None:
    with contextlib.suppress(Exception):
        _stream_handler().recent.clear()

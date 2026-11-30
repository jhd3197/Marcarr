"""Keep secrets out of logs, job messages and error payloads.

The app registers the secret values it holds (``set_secrets``) whenever its config
changes; ``scrub`` replaces them, and anything that looks like a credential, with
``••••`` (or the mask ``set_mask`` last set). ``RedactFilter`` does the same for
every log record a handler writes, tracebacks included. ``set_mask(mask, logger=)``
overrides the mask for one logger and its children; ``set_mask(mask)`` remains the
process-wide default.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Iterable
from typing import Any

MASK = "••••"
MIN_LEN = 6  # shorter values are too likely to match ordinary text
_mask = MASK

# Things that look like credentials even when we do not hold them.
PATTERNS = (
    re.compile(r"\b(sk-(?:proj-|ant-)?[A-Za-z0-9_\-]{12,})"),          # OpenAI / Anthropic
    re.compile(r"\b(AIza[0-9A-Za-z_\-]{30,})"),                        # Google
    re.compile(r"\b(mk_[A-Za-z0-9_\-]{20,})"),                         # Marcarr API keys
    re.compile(r"(?i)((?:x-plex-token|api[_-]?key|apikey|token|access_token)=)([^&\s\"']+)"),
    re.compile(r"(?i)(bearer\s+)([A-Za-z0-9._~+/\-]{12,}=*)"),
)

_lock = threading.Lock()
_values: tuple[str, ...] = ()


_logger_masks: dict[str, str] = {}  # logger name -> mask; children inherit (like logging)


def set_mask(mask: str | None = None, *, logger: str | None = None) -> str:
    """The mask scrub() and RedactFilter use when one is not passed.

    With no `logger`, this is the process-wide default. None restores MASK (••••).
    With `logger` (a logger name, or "" for the root), only that logger and its
    children use this mask; other loggers keep the default. mask=None removes
    the per-logger override.
    """
    global _mask
    if logger is not None:
        name = str(logger)
        if mask is None:
            _logger_masks.pop(name, None)
            return mask_for(name)
        _logger_masks[name] = str(mask)
        return _logger_masks[name]
    _mask = MASK if mask is None else str(mask)
    return _mask


def mask_for(logger: str | None = None) -> str:
    """The mask a logger's records should use: a per-logger override, else the default."""
    if logger is not None:
        name = str(logger)
        while True:
            if name in _logger_masks:
                return _logger_masks[name]
            if not name:
                break
            name = name.rpartition(".")[0]
    return _mask


def current_mask() -> str:
    return _mask


def set_secrets(values: Iterable[str | None]) -> None:
    """Replace the registered secret values (the longest first, so overlaps mask whole)."""
    global _values
    vals = {v.strip() for v in values if v and len(v.strip()) >= MIN_LEN}
    with _lock:
        _values = tuple(sorted(vals, key=len, reverse=True))


def add_secrets(values: Iterable[str | None]) -> None:
    with _lock:
        have = set(_values)
    set_secrets([*have, *values])


def scrub(text: str | None, mask: str | None = None) -> str:
    """The text with every registered secret and credential-looking token masked."""
    if not text:
        return text or ""
    used = _mask if mask is None else mask
    out = text
    for v in _values:
        if v in out:
            out = out.replace(v, used)
    def _sub(pat: re.Pattern[str]) -> Any:
        if pat.groups == 2:
            return lambda m: m.group(1) + used
        return used
    for pat in PATTERNS:
        out = pat.sub(_sub(pat), out)
    return out


class RedactFilter(logging.Filter):
    """A handler filter: the record's message and traceback, scrubbed."""

    _fmt = logging.Formatter()

    def __init__(self, name: str = "", mask: str | None = None) -> None:
        super().__init__(name)
        self.mask = mask

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001 - a bad format string is logged as it is
            return True
        used = self.mask if self.mask is not None else mask_for(record.name)
        clean = scrub(msg, mask=used)
        if clean != msg or record.args:
            record.msg, record.args = clean, ()
        if record.exc_info and not record.exc_text:
            record.exc_text = self._fmt.formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = scrub(record.exc_text, mask=used)
        return True

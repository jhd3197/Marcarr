"""File writes that never leave a half-written file behind, tolerant JSON reads, hashes.

On Windows an indexer, an antivirus scanner or a media server can hold a brief handle
on a file written a moment ago, and the final rename then fails with "Access is denied"
or a sharing violation although nothing is wrong. ``replace_file`` (used by every write
here) retries that for about a second before giving up.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

REPLACE_ATTEMPTS = 8
REPLACE_BACKOFF = 0.03  # seconds; grows linearly, about 1 s in all
_WINDOWS = sys.platform == "win32"
_SHARING = {5, 32, 33}  # access denied, sharing violation, lock violation


def _busy(exc: OSError) -> bool:
    return isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in _SHARING


def replace_file(src: Path | str, dst: Path | str, *, attempts: int | None = None,
                 backoff: float | None = None) -> None:
    """os.replace(src, dst), retried with a short backoff while another process holds
    the target (Windows). Elsewhere a PermissionError is real and raised at once."""
    tries = (attempts or REPLACE_ATTEMPTS) if _WINDOWS else 1
    step = REPLACE_BACKOFF if backoff is None else backoff
    for attempt in range(tries):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            if not _busy(exc) or attempt == tries - 1:
                raise
            time.sleep(step * (attempt + 1))


def _open_flags() -> int:
    flags = os.O_CREAT | os.O_EXCL | os.O_RDWR
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    if hasattr(os, "O_CLOEXEC"):
        flags |= os.O_CLOEXEC
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    return flags


def _open_temp(parent: Path, prefix: str, suffix: str = ".tmp", *,
               mode: int | None = None) -> tuple[int, Path]:
    """A new file in `parent`. `mode` defaults to default_mode() (the umask applied).

    Not tempfile.mkstemp, which creates files as 0600. The name is random; colliding
    with an existing name is retried."""
    flags = _open_flags()
    if mode is None:
        mode = default_mode()
    parent.mkdir(parents=True, exist_ok=True)
    for _ in range(64):
        path = parent / f"{prefix}{os.urandom(8).hex()}{suffix}"
        try:
            return os.open(path, flags, mode), path
        except FileExistsError:
            continue
    raise OSError(f"could not create a temporary file in {parent}")


def _umask_from_proc() -> int | None:
    """The process umask from /proc/self/status (Linux), or None. Does not change it."""
    try:
        with open("/proc/self/status", encoding="ascii") as fh:
            for line in fh:
                if line.startswith("Umask:"):
                    return int(line.split()[1], 8)
    except (OSError, ValueError, IndexError):
        return None
    return None


def _umask_from_probe(directory: Path | str | None = None) -> int:
    """The umask, by creating a throwaway file with mode 0o666 and reading what the
    kernel left. Does not call os.umask."""
    parent = Path(directory) if directory is not None else Path(tempfile.gettempdir())
    # 0o666 is the POSIX way to honour the umask: the kernel applies it, so the
    # file is not world-writable unless the umask is 0. (CodeQL flags the literal.)
    fd, tmp = _open_temp(parent, prefix=".umask-", mode=0o666)
    try:
        return 0o666 & ~stat.S_IMODE(os.fstat(fd).st_mode)
    finally:
        os.close(fd)
        with contextlib.suppress(OSError):
            os.unlink(tmp)


def current_umask() -> int:
    """The process umask, read without changing it.

    On Linux this is the Umask line in /proc/self/status. Elsewhere (and if that
    file is missing) a throwaway file is created with mode 0o666 and the kernel
    applies the umask. Never calls os.umask, which would briefly set it to 0 and
    could leave a file another thread creates in that moment world-writable."""
    found = _umask_from_proc()
    return _umask_from_probe() if found is None else found


def default_mode() -> int:
    """The mode a new file gets from the process's umask (0o644 with umask 022)."""
    return 0o666 & ~current_umask()


def atomic_write(path: Path | str, data: str | bytes, *, backup: bool = False,
                 mode: int | None = None) -> None:
    """Write to a temp file beside `path`, then rename it over `path`.

    A crash mid-write leaves the old file untouched. With backup, the previous
    file is copied to "<name>.bak" first.

    `mode` (e.g. 0o600 for secrets) is best effort. Without it the file keeps the mode
    of the one it replaces, or, for a new file, what the umask gives (0o644 usually), so a
    media server or another account that reads the file still can. Pass mode=0o600 for
    anything secret.

    The temp file is created at default_mode() (the umask applied); the process umask
    is never changed (see current_umask)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if backup and p.is_file():
        with contextlib.suppress(OSError):
            shutil.copy2(p, p.with_name(p.name + ".bak"))
    fd, tmp = _open_temp(p.parent, prefix=f".{p.name}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data.encode("utf-8") if isinstance(data, str) else data)
            f.flush()
            os.fsync(f.fileno())
            fd = -1  # fdopen closed it
        if mode is None:
            try:
                mode = stat.S_IMODE(p.stat().st_mode)
            except OSError:
                mode = None  # already 0o666 & ~umask from _open_temp
        if mode is not None:
            with contextlib.suppress(OSError):  # fails quietly on Windows
                os.chmod(tmp, mode)
        replace_file(tmp, p)
    except BaseException:
        if fd >= 0:
            with contextlib.suppress(OSError):
                os.close(fd)
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _dump(obj: Any, indent: int | None, default: Any, newline: bool) -> str:
    return json.dumps(obj, indent=indent, ensure_ascii=False, default=default) + (
        "\n" if newline else "")


def atomic_write_json(path: Path | str, obj: Any, *, indent: int | None = 2,
                      newline: bool = True, **kw: Any) -> None:
    """JSON (UTF-8, not ASCII-escaped) written atomically; newline=False leaves off the
    trailing "\\n". Other keywords (mode, backup) go to atomic_write."""
    atomic_write(path, _dump(obj, indent, None, newline), **kw)


def write_text(path: Path | str, text: str, **kw: Any) -> None:
    """atomic_write for text (UTF-8); mode= as there."""
    atomic_write(path, text, **kw)


def write_json(path: Path | str, obj: Any, *, indent: int | None = 2,
               default: Any = None, newline: bool = True, **kw: Any) -> None:
    """atomic_write of `obj` as JSON; `default` as for json.dumps, newline=False leaves
    off the trailing newline, mode= as for atomic_write."""
    atomic_write(path, _dump(obj, indent, default, newline), **kw)


def read_json(path: Path | str | None, default: Any = None, *, object_only: bool = True) -> Any:
    """The JSON stored at `path`, or `default` ({} when None) when the file is missing,
    unreadable or not valid JSON. With object_only (the default) anything other than a
    JSON object also gives `default`, so ``read_json(p).get(...)`` is always safe."""
    fallback = {} if default is None else default
    if path is None:
        return fallback
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback
    if object_only and not isinstance(value, dict):
        return fallback
    return value


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path | str, chunk: int = 1 << 20) -> str:
    """SHA-256 (hex) of a file's bytes, read a megabyte at a time."""
    found = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(chunk), b""):
            found.update(block)
    return found.hexdigest()


def inside(path: Path | str, roots: Iterable[Path | str]) -> bool:
    """Whether `path`, symlinks resolved, lies within one of `roots`. Compared without
    case where the filesystem ignores it (Windows)."""
    try:
        target = Path(os.path.normcase(Path(path).resolve()))
        bases = [Path(os.path.normcase(Path(root).resolve())) for root in roots]
    except OSError:
        return False
    return any(target == base or target.is_relative_to(base) for base in bases)

"""How Marcarr runs other programs (ffmpeg, ffprobe).

**Stopping.** `start()` and `run()` are `subprocess.Popen` and `subprocess.run` for
programs that must really end when they are stopped or time out. On Windows the ffmpeg
on PATH can be a small launcher (Chocolatey and Scoop install one) that runs the real
one as its child, and ending a process there leaves its children alone: the real ffmpeg
went on reading the film, and a timeout only came back once it was done, because it
still held the output pipe. So on Windows each program gets its own job object. Its
children join the job by themselves and the job is ended as a whole; nothing else is in
it. Everywhere else this is plain subprocess.

**Priority.** Analysis programs get a lower OS priority during a backfill: a context
variable, off unless a backfill job turns it on. `install()` wraps `subprocess.Popen`
and `subprocess.run` once at start so Prompture's ffmpeg calls are included, not only
Marcarr's own. User-triggered analysis on another thread is untouched: the flag is
per-task.
"""

from __future__ import annotations

import contextlib
import contextvars
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from typing import Any

LOW = contextvars.ContextVar("marcarr_low_priority", default=False)

# Windows: documented constant, so this module imports on Linux too.
BELOW_NORMAL_PRIORITY_CLASS = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000)

STOP_SECONDS = 5.0  # how long a stopped program gets to be gone (Windows)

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


class Running:
    """A started program. As a context manager it lets go of the program at the end."""

    def __init__(self, cmd: list[str], **kw: Any):
        # looked up here, not at import: install() may have wrapped it
        self.proc: subprocess.Popen[Any] = subprocess.Popen(cmd, **kw)

    def stop(self) -> None:
        self.proc.kill()
        self.proc.wait()

    def close(self) -> None:
        """Nothing to let go of here; a job has a handle."""

    def __enter__(self) -> Running:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


if sys.platform == "win32":
    import ctypes
    import ctypes.wintypes as w

    CREATE_SUSPENDED = 0x4
    SYNCHRONIZE = 0x100000
    ADOPT = 0x1 | 0x100 | 0x800  # PROCESS_TERMINATE, _SET_QUOTA, _SUSPEND_RESUME
    KILL_ON_JOB_CLOSE = 0x2000
    PROCESS_ID_LIST, EXTENDED_LIMITS = 3, 9  # JOBOBJECTINFOCLASS

    class _ProcessIds(ctypes.Structure):  # JOBOBJECT_BASIC_PROCESS_ID_LIST
        _fields_ = [("assigned", w.DWORD), ("listed", w.DWORD), ("ids", ctypes.c_size_t * 64)]

    class _Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("process_time", w.LARGE_INTEGER), ("job_time", w.LARGE_INTEGER),
                    ("flags", w.DWORD), ("min_working_set", ctypes.c_size_t),
                    ("max_working_set", ctypes.c_size_t), ("active_processes", w.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", w.DWORD),
                    ("scheduling", w.DWORD), ("io", ctypes.c_ulonglong * 6),
                    ("memory", ctypes.c_size_t * 4)]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _nt = ctypes.WinDLL("ntdll")
    for _fn, _result, _args in (
            (_k32.CreateJobObjectW, w.HANDLE, (w.LPVOID, w.LPCWSTR)),
            (_k32.SetInformationJobObject, w.BOOL, (w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD)),
            (_k32.QueryInformationJobObject, w.BOOL,
             (w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, w.LPVOID)),
            (_k32.AssignProcessToJobObject, w.BOOL, (w.HANDLE, w.HANDLE)),
            (_k32.TerminateJobObject, w.BOOL, (w.HANDLE, w.UINT)),
            (_k32.OpenProcess, w.HANDLE, (w.DWORD, w.BOOL, w.DWORD)),
            (_k32.WaitForSingleObject, w.DWORD, (w.HANDLE, w.DWORD)),
            (_k32.CloseHandle, w.BOOL, (w.HANDLE,)),
            (_nt.NtResumeProcess, w.LONG, (w.HANDLE,))):
        _fn.restype, _fn.argtypes = _result, _args

    def _new_job() -> int | None:
        """A job that ends with its handle, so ffmpeg does not outlive Marcarr either."""
        job: int | None = _k32.CreateJobObjectW(None, None)
        limits = _Limits(flags=KILL_ON_JOB_CLOSE)
        if job and not _k32.SetInformationJobObject(job, EXTENDED_LIMITS, ctypes.byref(limits),
                                                    ctypes.sizeof(limits)):
            _k32.CloseHandle(job)
            return None
        return job

    class _InJob(Running):
        """Without a job (Windows refused one) this stops the program alone, like Running."""

        def __init__(self, cmd: list[str], **kw: Any):
            self.job = _new_job()
            if self.job:  # suspended: a launcher must be in the job before it starts its child
                kw["creationflags"] = kw.get("creationflags", 0) | CREATE_SUSPENDED
            try:
                super().__init__(cmd, **kw)
                if self.job:
                    self._adopt()
            except BaseException:
                self.close()
                raise

        def _adopt(self) -> None:
            # its number can't be another process's by now: Popen holds the process open
            handle = _k32.OpenProcess(ADOPT, False, self.proc.pid)
            joined = handle and _k32.AssignProcessToJobObject(self.job, handle)
            resumed = handle and _nt.NtResumeProcess(handle) >= 0
            if handle:
                _k32.CloseHandle(handle)
            if not resumed:
                self.proc.kill()
                raise OSError(f"Windows would not start {self.proc.args!r}")
            if not joined:
                self.close()

        def stop(self) -> None:
            if not self.job:
                super().stop()
                return
            running = _ProcessIds()
            _k32.QueryInformationJobObject(self.job, PROCESS_ID_LIST, ctypes.byref(running),
                                           ctypes.sizeof(running), None)
            handles = [h for pid in running.ids[:running.listed]
                       if (h := _k32.OpenProcess(SYNCHRONIZE, False, pid))]
            _k32.TerminateJobObject(self.job, 1)
            # a process still has its files open for a moment, and those can't be replaced
            deadline = time.monotonic() + STOP_SECONDS
            for h in handles:
                _k32.WaitForSingleObject(h, max(int((deadline - time.monotonic()) * 1000), 0))
                _k32.CloseHandle(h)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=max(deadline - time.monotonic(), 0))

        def close(self) -> None:
            if self.job:
                _k32.CloseHandle(self.job)
                self.job = None


def start(cmd: list[str], **kw: Any) -> Running:
    """subprocess.Popen(cmd, **kw), to be stopped with everything it started."""
    if sys.platform == "win32":
        return _InJob(cmd, **kw)
    return Running(cmd, **kw)


def run(cmd: list[str], timeout: float | None) -> subprocess.CompletedProcess[bytes]:
    """subprocess.run(cmd, capture_output=True) whose timeout ends what cmd started too."""
    if sys.platform != "win32":
        return subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
    with start(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as running:
        try:
            out, err = running.proc.communicate(timeout=timeout)
        except BaseException:
            running.stop()
            with contextlib.suppress(subprocess.TimeoutExpired):
                running.proc.communicate(timeout=STOP_SECONDS)  # closes the pipes
            raise
        return subprocess.CompletedProcess(cmd, running.proc.returncode, out, err)

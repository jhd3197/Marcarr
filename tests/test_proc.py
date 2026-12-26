"""Stopping an ffmpeg that a launcher started, as Chocolatey's and Scoop's do on Windows."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from marcarr import proc
from marcarr.stages import signals, subs

windows = pytest.mark.skipif(sys.platform != "win32", reason="only Windows has these launchers")

# writes down its process number, sends one 64x36 frame, then stays for longer than a test
# takes. Exactly one: more would wait in the pipe, and closing that ends the program by itself
FFMPEG = """
import os, sys, time
from pathlib import Path
Path(__file__).with_name("pid").write_text(str(os.getpid()))
sys.stdout.buffer.write(bytes(64 * 36 * 3))
sys.stdout.flush()
time.sleep(60)
"""


@pytest.fixture
def launcher(tmp_path: Path) -> Path:
    """An "ffmpeg" that runs the real one (above) as its child and waits for it."""
    (tmp_path / "real.py").write_text(FFMPEG)
    out = tmp_path / "ffmpeg.cmd"
    out.write_text(f'@"{sys.executable}" "{tmp_path / "real.py"}"\n')
    return out


@pytest.fixture
def bystander() -> Iterator[subprocess.Popen[bytes]]:
    """A program somebody else started."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    yield p
    p.kill()
    p.wait()


def child(launcher: Path) -> int | None:
    pid = launcher.with_name("pid")
    text = pid.read_text() if pid.exists() else ""
    return int(text) if text else None


def is_running(pid: int | None) -> bool:
    assert pid is not None, "the launcher never got to its child"
    handle = proc._k32.OpenProcess(proc.SYNCHRONIZE, False, pid)
    if not handle:
        return False
    try:
        return proc._k32.WaitForSingleObject(handle, 0) != 0  # 0: it has ended
    finally:
        proc._k32.CloseHandle(handle)


@windows
def test_cancel_ends_the_subtitle_read_behind_a_launcher(launcher, bystander):
    cancel = threading.Event()

    def progress(_share: float) -> None:
        if child(launcher):
            assert is_running(child(launcher))
            cancel.set()

    with pytest.raises(RuntimeError, match="cancelled"):
        subs.extract_stream(str(launcher), "film.mkv", 0, timeout=40, total=60.0,
                            progress=progress, cancel=cancel)
    assert not is_running(child(launcher))
    assert bystander.poll() is None


@windows
def test_a_dropped_frames_pass_ends_behind_a_launcher(launcher):
    frames = signals.frames("film.mkv", 64, 36, ffmpeg=str(launcher))
    next(frames)
    assert is_running(child(launcher))
    frames.close()
    assert not is_running(child(launcher))


@windows
def test_timeout_ends_the_program_behind_a_launcher(launcher):
    for seconds in (3, 10, 20):  # a busy machine may need longer to get to the child
        began = time.monotonic()
        with pytest.raises(subprocess.TimeoutExpired):
            subs.duration(str(launcher), "film.mkv", timeout=seconds)
        assert time.monotonic() - began < seconds + 20  # the child alone would take a minute
        if child(launcher):
            break
    assert not is_running(child(launcher))


@windows
def test_a_program_still_stops_when_windows_refuses_a_job(monkeypatch):
    monkeypatch.setattr(proc, "_new_job", lambda: None)
    with proc.start([sys.executable, "-c", "import time; time.sleep(60)"]) as running:
        running.stop()
        assert running.proc.wait(timeout=5) != 0


@windows
def test_a_backfill_keeps_its_low_priority_in_a_job():
    proc.install()
    code = "import ctypes as c; print(c.windll.kernel32.GetPriorityClass(c.c_void_p(-1)))"
    with proc.prefer_low():
        low = proc.run([sys.executable, "-c", code], 30)
    assert int(low.stdout) == proc.BELOW_NORMAL_PRIORITY_CLASS


def test_run_is_subprocess_run_with_the_output_captured():
    code = "import sys; print('out'); sys.stderr.write('err'); sys.exit(3)"
    r = proc.run([sys.executable, "-c", code], 30)
    assert (r.returncode, r.stdout.strip(), r.stderr) == (3, b"out", b"err")
    with pytest.raises(FileNotFoundError):
        proc.run(["definitely-not-a-program"], 30)
    with pytest.raises(subprocess.TimeoutExpired):
        proc.run([sys.executable, "-c", "import time; time.sleep(60)"], 0.5)

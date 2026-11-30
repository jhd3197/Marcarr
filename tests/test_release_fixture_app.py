"""The in-repo release fixture is a stand-in for a calling app (FansCut, Doblarr)."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "release-app"
SCRIPTS = Path(__file__).resolve().parents[1] / "scripts" / "standalone"


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(FIXTURE) + os.pathsep + env.get("PYTHONPATH", "")
    return env


def test_fixture_version_and_init() -> None:
    out = subprocess.check_output(
        [sys.executable, "-m", "fixtureapp", "--version"],
        cwd=FIXTURE,
        env=_env(),
        text=True,
    )
    assert out.strip() == "0.0.1"
    version = subprocess.check_output(
        [sys.executable, str(SCRIPTS / "read-version.py"), str(FIXTURE / "fixtureapp" / "__init__.py")],
        text=True,
    )
    assert version.strip() == "0.0.1"


def test_fixture_serves_health_ui_and_config(tmp_path: Path) -> None:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    config = tmp_path / "config.yaml"
    data = tmp_path / "data"
    env = _env()
    env["FIXTUREAPP_CONFIG"] = str(config)
    env["FIXTUREAPP_DATA_DIR"] = str(data)
    proc = subprocess.Popen(
        [sys.executable, "-m", "fixtureapp", "serve", "--host", "127.0.0.1", "--port", str(port)],
        cwd=FIXTURE,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        body = None
        for _ in range(50):
            if proc.poll() is not None:
                err = proc.stderr.read().decode() if proc.stderr else ""
                raise AssertionError(f"fixtureapp exited early: {err}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/fixture-health", timeout=1) as resp:
                    body = json.loads(resp.read().decode())
                break
            except OSError:
                time.sleep(0.1)
        assert body["ok"] is True and body["version"] == "0.0.1"
        assert body["data_dir"] == str(data)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1) as resp:
            page = resp.read().decode()
        assert 'id="root"' in page
        assert config.is_file()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_fixture_honors_data_dir_env_alias(tmp_path: Path) -> None:
    """The packaged smoke test sets data_dir_env: FIXTURE_DATA_HOME, not FIXTUREAPP_DATA_DIR."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    config = tmp_path / "config.yaml"
    data = tmp_path / "home-data"
    other = tmp_path / "default-data"
    env = _env()
    env["FIXTUREAPP_CONFIG"] = str(config)
    env["FIXTURE_DATA_HOME"] = str(data)
    env["FIXTUREAPP_DATA_DIR"] = str(other)
    proc = subprocess.Popen(
        [sys.executable, "-m", "fixtureapp", "serve", "--host", "127.0.0.1", "--port", str(port)],
        cwd=FIXTURE,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        body = None
        for _ in range(50):
            if proc.poll() is not None:
                err = proc.stderr.read().decode() if proc.stderr else ""
                raise AssertionError(f"fixtureapp exited early: {err}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/fixture-health", timeout=1) as resp:
                    body = json.loads(resp.read().decode())
                break
            except OSError:
                time.sleep(0.1)
        assert body is not None
        assert body["data_dir"] == str(data)
        assert data.is_dir()
        assert not other.exists()
        assert config.is_file()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

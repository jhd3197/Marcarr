"""The ffmpeg in the release downloads is pinned, and the smoke tests make a video with it."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts" / "standalone"


def _pins() -> dict[str, str]:
    text = (SCRIPTS / "versions.env").read_text(encoding="utf-8")
    return dict(re.findall(r"^([A-Z0-9_]+)=(.*)$", text, re.MULTILINE))


def _smoke() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ffmpeg_smoke", SCRIPTS / "ffmpeg-smoke.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("platform", ["WIN64", "LINUX64", "LINUXARM64"])
def test_ffmpeg_is_one_release_build_with_a_checksum(platform: str) -> None:
    pins = _pins()
    url = pins[f"FFMPEG_{platform}_URL"]
    assert "/download/autobuild-" in url
    assert re.search(rf"/ffmpeg-n\d+\.\d+[^/]*-{platform.lower()}-gpl-\d+\.\d+\.(zip|tar\.xz)$", url)
    assert re.fullmatch(r"[0-9a-f]{64}", pins[f"FFMPEG_{platform}_SHA256"])


def test_no_build_script_takes_the_newest_ffmpeg() -> None:
    for rel in ("scripts/standalone/build.sh", "scripts/windows/build-portable.ps1"):
        assert "download/latest" not in (ROOT / rel).read_text(encoding="utf-8"), rel


@pytest.mark.parametrize(
    ("version", "knows", "code"),
    [
        ("6", {"-filter_complex_script"}, 0),
        ("8", {"-filter_complex_script", "-/filter_complex"}, 0),
        ("9", {"-/filter_complex"}, 0),
        ("one that reads no graph files", set(), 1),
    ],
)
def test_smoke_video_with_each_ffmpeg(
    version: str, knows: set[str], code: int, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str], tmp_path: Path,
) -> None:
    smoke = _smoke()

    def run(args: list[str]) -> subprocess.CompletedProcess[str]:
        if "-count_frames" in args:
            streams = [{"codec_name": "h264", "nb_read_frames": "50"},
                       {"codec_name": "aac", "nb_read_frames": "88"}]
            return subprocess.CompletedProcess(args, 0, json.dumps({"streams": streams}), "")
        option = next(a for a in args if "filter_complex" in a)
        if option in knows:
            return subprocess.CompletedProcess(args, 0, "", "")
        return subprocess.CompletedProcess(args, 8, "", f"Unrecognized option '{option[1:]}'.")

    monkeypatch.setattr(smoke, "run", run)
    assert smoke.main(tmp_path) == code, version
    out = capsys.readouterr()
    assert all(option in out.out for option in knows)
    if code:
        assert "Unrecognized option" in out.err


def test_a_short_video_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    smoke = _smoke()
    streams = json.dumps({"streams": [{"codec_name": "h264", "nb_read_frames": "25"},
                                      {"codec_name": "aac", "nb_read_frames": "44"}]})
    monkeypatch.setattr(smoke, "run",
                        lambda args: subprocess.CompletedProcess(args, 0, streams, ""))
    assert smoke.main(tmp_path) == 1


def test_smoke_video_with_the_installed_ffmpeg() -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg is not installed")
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPTS / "ffmpeg-smoke.py"), str(Path(ffmpeg).parent)],
        check=False, text=True, capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert "made a video" in result.stdout


@pytest.mark.skipif(sys.platform == "win32", reason="build.sh is run on Linux and macOS runners")
@pytest.mark.parametrize("same", [True, False])
def test_build_stops_at_a_wrong_checksum(same: bool, tmp_path: Path) -> None:
    """build.sh with a fake curl: a stub Python, then an ffmpeg archive that is or isn't ours."""

    def archive(name: str, mode: str, *files: str) -> Path:
        path = tmp_path / name
        with tarfile.open(path, mode) as tar:
            for file in files:
                body = b"#!/bin/sh\necho stub\nexit 7\n"
                info = tarfile.TarInfo(file)
                info.size, info.mode = len(body), 0o755
                tar.addfile(info, io.BytesIO(body))
        return path

    python = archive("python.tar.gz", "w:gz", "python/bin/python")
    ffmpeg = archive("ffmpeg.tar.xz", "w:xz", "ff/bin/ffmpeg", "ff/bin/ffprobe")

    scripts = tmp_path / "scripts"
    shutil.copytree(SCRIPTS, scripts)
    if same:
        pins = scripts / "versions.env"
        digest = hashlib.sha256(ffmpeg.read_bytes()).hexdigest()
        pins.write_text(pins.read_text().replace(_pins()["FFMPEG_LINUX64_SHA256"], digest))

    fake = tmp_path / "bin" / "curl"
    fake.parent.mkdir()
    fake.write_text(f'#!/bin/sh\ncase "$2" in *cpython*) f={python} ;; *) f={ffmpeg} ;; esac\n'
                    'cp "$f" "$4"\n')
    fake.chmod(0o755)
    env = {**os.environ, "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}",
           "APP_NAME": "App", "PACKAGE_NAME": "app", "PYTHON_MODULE": "app", "VERSION": "1.0.0",
           "ASSET_BRANCH": "main", "PLATFORM": "linux-x64", "OUT": str(tmp_path / "out")}
    result = subprocess.run(["bash", str(scripts / "build.sh")], check=False, text=True,
                            capture_output=True, env=env, cwd=tmp_path)
    # The stub ffmpeg exits with 7, so that code means the build went on to run it.
    assert ("sha256 mismatch" in result.stderr) is not same, result.stderr
    assert result.returncode == (7 if same else 1), result.stderr

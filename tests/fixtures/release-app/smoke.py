"""The app's own smoke script (``smoke_script``), run inside the packaged app.

A real app does its main job here, small enough for a few seconds. The fixture checks
what it is given: the packaged app, the bundled ffmpeg and an empty folder to write in.
"""

import os
import shutil
import subprocess
from pathlib import Path

import fixtureapp

tree = Path.cwd().resolve()
work = Path(os.environ["SMOKE_DIR"])
ffmpeg = shutil.which("ffmpeg")

if not Path(fixtureapp.__file__).resolve().is_relative_to(tree):
    raise SystemExit(f"not the packaged app: {fixtureapp.__file__}")
if not ffmpeg or Path(ffmpeg).resolve().parent != tree / "ffmpeg":
    raise SystemExit(f"not the bundled ffmpeg: {ffmpeg}")
if any(work.iterdir()):
    raise SystemExit(f"{work} is not empty")

subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=duration=1",
                "-c:v", "libx264", str(work / "clip.mp4")], check=True, timeout=120)
print(f"fixtureapp {fixtureapp.__version__} made a {(work / 'clip.mp4').stat().st_size} byte clip")

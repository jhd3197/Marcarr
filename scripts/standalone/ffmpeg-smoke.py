"""Make a tiny video with a bundled ffmpeg, through a filter graph read from a file.

    python ffmpeg-smoke.py <folder with ffmpeg and ffprobe>

Run by smoke.sh and smoke.ps1 with the bundled Python, so it only uses the standard
library. ``ffmpeg -version`` still works in a build that cannot do what the apps need.

ffmpeg renamed the option that reads a graph from a file: ffmpeg 6 only knows
-filter_complex_script, 7 and 8 know both, and 9 only knows -/filter_complex. One of them
has to work. An app that needs a particular one checks that in its own smoke script.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

GRAPH_OPTIONS = ("-/filter_complex", "-filter_complex_script")
FPS = 25
INPUTS = (
    f"testsrc2=size=640x360:rate={FPS}:duration=1",
    f"smptebars=size=640x360:rate={FPS}:duration=1",
    "sine=frequency=440:duration=1",
    "sine=frequency=880:duration=1",
)
GRAPH = """\
[0:v]scale=320:180,setsar=1,format=yuv420p[v0];
[1:v]scale=320:180,setsar=1,format=yuv420p[v1];
[v0][2:a][v1][3:a]concat=n=2:v=1:a=1[v][a]
"""
TIMEOUT = 120


def run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          errors="replace", timeout=TIMEOUT, check=False)


def make_video(ffmpeg: str, option: str, graph: Path, video: Path) -> str:
    """Join the test clips into ``video``. Returns what went wrong, or an empty string."""
    inputs = [arg for source in INPUTS for arg in ("-f", "lavfi", "-i", source)]
    done = run([ffmpeg, "-hide_banner", "-v", "error", "-y", *inputs, option, str(graph),
                "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
                "-c:a", "aac", str(video)])
    if done.returncode:
        return done.stderr.strip() or f"exit code {done.returncode}"
    return ""


def check_video(ffprobe: str, video: Path) -> str:
    """Read ``video`` back. Returns what is wrong with it, or an empty string."""
    done = run([ffprobe, "-v", "error", "-count_frames", "-show_entries",
                "stream=codec_name,nb_read_frames", "-of", "json", str(video)])
    if done.returncode:
        return done.stderr.strip() or f"ffprobe exit code {done.returncode}"
    frames = {s.get("codec_name"): int(s.get("nb_read_frames") or 0)
              for s in json.loads(done.stdout).get("streams", [])}
    if frames.get("h264") != 2 * FPS or not frames.get("aac"):
        return f"expected {2 * FPS} h264 frames and aac sound, got {frames}"
    return ""


def main(folder: Path) -> int:
    exe = ".exe" if sys.platform == "win32" else ""
    ffmpeg, ffprobe = str(folder / f"ffmpeg{exe}"), str(folder / f"ffprobe{exe}")
    works, problems = [], []
    with tempfile.TemporaryDirectory() as tmp:
        graph = Path(tmp) / "graph.txt"
        graph.write_text(GRAPH, encoding="utf-8")
        for number, option in enumerate(GRAPH_OPTIONS):
            video = Path(tmp) / f"{number}.mp4"
            problem = make_video(ffmpeg, option, graph, video) or check_video(ffprobe, video)
            if problem:
                problems.append(f"{option}: {problem}")
            else:
                works.append(option)
    if not works:
        print("the bundled ffmpeg cannot make a video from a filter graph in a file:",
              *problems, sep="\n", file=sys.stderr)
        return 1
    print(f"ffmpeg made a video from a filter graph in a file ({', '.join(works)})")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1])))

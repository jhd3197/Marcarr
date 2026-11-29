#!/usr/bin/env python3
"""Print the standalone matrix (JSON) for the platforms argument (all or a comma list)."""

from __future__ import annotations

import json
import sys

LEGS: list[dict[str, object]] = [
    {"platform": "linux-x64", "runner": "ubuntu-24.04", "libc": "gnu", "make_app": "0", "timeout": 45},
    {"platform": "linux-arm64", "runner": "ubuntu-24.04-arm", "libc": "gnu", "make_app": "0", "timeout": 45},
    {"platform": "linux-musl-x64", "runner": "ubuntu-24.04", "libc": "musl", "make_app": "0", "timeout": 120},
    {"platform": "linux-musl-arm64", "runner": "ubuntu-24.04-arm", "libc": "musl", "make_app": "0", "timeout": 120},
    {"platform": "osx-arm64", "runner": "macos-15", "libc": "darwin", "make_app": "1", "timeout": 60},
    {"platform": "osx-x64", "runner": "macos-15-intel", "libc": "darwin", "make_app": "1", "timeout": 60},
]


def select(platforms: str) -> list[dict[str, object]]:
    wanted = "".join(platforms.split())
    if wanted in ("", "all"):
        return list(LEGS)
    names = [n for n in wanted.split(",") if n]
    return [leg for leg in LEGS if str(leg["platform"]) in names]


def main() -> int:
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    json.dump(select(arg), sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

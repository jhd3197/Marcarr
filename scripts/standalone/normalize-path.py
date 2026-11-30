#!/usr/bin/env python3
"""Normalize joined relative paths so tools like setup-node never see ././foo.

setup-node rejects a cache-dependency-path that contains a "." or ".."
segment, which is what you get from joining project_dir="." with
ui_package_dir="." into ././package-lock.json.

Usage:
  normalize-path.py normalize PATH
  normalize-path.py join PART [PART...]
"""

from __future__ import annotations

import sys


def normalize(path: str | None) -> str:
    if not path:
        return ""
    p = str(path).strip().replace("\\", "/")
    if not p:
        return ""
    abs_ = p.startswith("/")
    parts: list[str] = []
    for seg in p.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts and parts[-1] != "..":
                parts.pop()
            elif not abs_:
                parts.append("..")
            continue
        parts.append(seg)
    out = "/".join(parts)
    if abs_:
        return f"/{out}" if out else "/"
    return out


def join(*parts: str) -> str:
    abs_ = False
    chunks: list[str] = []
    for raw in parts:
        n = normalize(raw)
        if not n:
            continue
        if n.startswith("/"):
            abs_ = True
            chunks = [n.lstrip("/")]
            continue
        chunks.append(n)
    if not chunks:
        return "/" if abs_ else "."
    out = "/".join(c for c in chunks if c)
    return f"/{out}" if abs_ else out


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"-h", "--help"}:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    cmd, rest = args[0], args[1:]
    if cmd == "join":
        print(join(*rest))
        return 0
    if cmd == "normalize":
        print(normalize(rest[0] if rest else ""))
        return 0
    print(normalize(cmd))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

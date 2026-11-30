#!/usr/bin/env python3
"""Fail if a built web UI bundle contains more than one copy of React.

Vite can emit two Reacts when packages/settings-kit/node_modules/react exists
alongside ui/node_modules/react. Each copy exports useState as a thin wrapper
around its own dispatcher (``useState=function(e){return X.H.useState(e)}``).
Two wrappers share one DOM but not one dispatcher, so kit hooks such as
useDraft throw: Cannot read properties of null (reading 'useState').

Usage: check-single-react.py [path-to-dist-or-js]
Exit 2 if more than one React is present, 1 on usage/IO errors, 0 if ok or if
the tree has no React (a static UI).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Public React.useState export from a production React 18/19 CJS bundle.
USESTATE_EXPORT = re.compile(
    r"useState=function\([^)]*\)\{return \w+\.H\.useState\("
)
# Present even if minification changes the export shape slightly.
REACT_MARKER = "__CLIENT_INTERNALS_DO_NOT_USE_OR_WARN_USERS_THEY_CANNOT_UPGRADE"


def collect_js(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    files: list[Path] = []
    for p in root.rglob("*"):
        if p.suffix == ".js" and p.is_file():
            files.append(p)
    return files


def check(root: Path) -> int:
    files = collect_js(root)
    if not files:
        print(f"check-single-react: no .js under {root} (nothing to check)")
        return 0
    total = 0
    saw_react = False
    details: list[str] = []
    for p in files:
        text = p.read_text(encoding="utf-8", errors="replace")
        if REACT_MARKER in text:
            saw_react = True
        n = len(USESTATE_EXPORT.findall(text))
        if n:
            details.append(f"{p}: {n} React useState export(s)")
            total += n
    if not saw_react and total == 0:
        print(f"check-single-react: no React in {root} (static UI, ok)")
        return 0
    print("check-single-react:", "; ".join(details) or f"no useState exports in {root}")
    print(f"check-single-react: {total} copy(ies) of React in {root}")
    if total == 1:
        return 0
    if total == 0:
        print(
            "check-single-react: React markers found but no useState export "
            "matched; the checker may need an update",
            file=sys.stderr,
        )
        return 1
    print(
        "check-single-react: expected exactly one React in the bundle "
        "(two copies make hooks such as useDraft throw on /settings)",
        file=sys.stderr,
    )
    return 2


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "path",
        nargs="?",
        default="ui/dist",
        help="built UI directory or a single .js file (default: ui/dist)",
    )
    args = p.parse_args(argv)
    root = Path(args.path)
    if not root.exists():
        print(f"check-single-react: {root} does not exist", file=sys.stderr)
        return 1
    return check(root)


if __name__ == "__main__":
    sys.exit(main())

"""CLI: ``python -m fixtureapp --version`` and ``python -m fixtureapp serve``."""

from __future__ import annotations

import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__

HEALTH_PATH = "/fixture-health"
DEFAULT_PORT = 8099


def _write_config() -> None:
    path = os.environ.get("FIXTUREAPP_CONFIG")
    if not path:
        return
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("fixture: true\n", encoding="utf-8")
    data = _data_dir()
    if data:
        Path(data).mkdir(parents=True, exist_ok=True)


def _data_dir() -> str | None:
    # The fixture caller sets data_dir_env: FIXTURE_DATA_HOME, so the launcher
    # and smoke tests export that instead of FIXTUREAPP_DATA_DIR.
    return os.environ.get("FIXTURE_DATA_HOME") or os.environ.get("FIXTUREAPP_DATA_DIR")


def _ui_root() -> Path | None:
    pkg = Path(__file__).resolve().parent
    for candidate in (pkg / "static", Path(__file__).resolve().parents[1] / "web"):
        index = candidate / "index.html"
        if index.is_file():
            return candidate
    return None


def _handler(ui_root: Path | None) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:  # noqa: A003
            return

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path == HEALTH_PATH:
                body = json.dumps({
                    "ok": True,
                    "version": __version__,
                    "data_dir": _data_dir(),
                    "cwd": os.getcwd(),
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path in {"", "/"}:
                path = "/index.html"
            if ui_root is not None:
                target = (ui_root / path.lstrip("/")).resolve()
                try:
                    target.relative_to(ui_root.resolve())
                except ValueError:
                    self.send_error(404)
                    return
                if target.is_file():
                    data = target.read_bytes()
                    ctype = "text/html" if target.suffix == ".html" else "application/octet-stream"
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
            self.send_error(404)

    return Handler


def serve(host: str, port: int) -> None:
    _write_config()
    httpd = ThreadingHTTPServer((host, port), _handler(_ui_root()))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass  # the smoke test stops the server
    finally:
        httpd.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fixtureapp")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="cmd")
    serve_p = sub.add_parser("serve", help="serve the health endpoint and static UI")
    serve_p.add_argument("--host", default="127.0.0.1")
    serve_p.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    if args.cmd == "serve":
        serve(args.host, args.port)
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

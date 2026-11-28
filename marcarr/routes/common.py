"""What every route module shares: the Core, the views, scopes, media caching."""

from __future__ import annotations

import hashlib
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import Depends, HTTPException, Request

from ..auth import DATA_SCOPES, REGISTER
from ..common.errors import MarcarrError, NotFoundError
from ..common.security import RateLimited, client_ip, is_local, rate_limit, take
from ..common.urlguard import check_url
from ..core import Core
from ..views import Views

_core: Core | None = None
_views: Views | None = None


def set_core(core: Core) -> None:
    global _core, _views
    _core = core
    _views = Views(core)


def core() -> Core:
    if _core is None:
        raise RuntimeError("the app has no Core yet")
    return _core


def views() -> Views:
    if _views is None:
        raise RuntimeError("the app has no Core yet")
    return _views


SESSION_COOKIE = "marcarr_session"
NEEDS_SETUP = ("Marcarr has no admin key yet: open it on the machine it runs on to finish setup, "
               "use the setup code from its log, set MARCARR_ADMIN_KEY, or run `marcarr admin-key`")
NEEDS_SIGN_IN = ("Sign in: this needs the admin key (or a web session) or an app key "
                 "in the X-Api-Key header")


def presented_key(request: Request) -> str:
    """An API key from X-Api-Key or ``Authorization: Bearer``. Keys in the URL are refused:
    they end up in logs, history and Referer headers."""
    if "apikey" in request.query_params:
        raise HTTPException(400, "send the key in the X-Api-Key header (or Authorization: Bearer), "
                                 "not in the URL")
    key = request.headers.get("X-Api-Key", "").strip()
    if not key:
        auth = request.headers.get("Authorization", "")
        if auth[:7].lower() == "bearer ":
            key = auth[7:].strip()
    return key


def has_session(request: Request) -> bool:
    token = request.cookies.get(SESSION_COOKIE, "")
    return bool(token) and core().keys.check_session(token)


def local_open(request: Request) -> bool:
    """May this caller use Marcarr without any key? Only this machine itself: always while
    there is no admin key (setup), afterwards while server.trust_localhost is on."""
    if not is_local(request):
        return False
    c = core()
    return c.cfg.server.trust_localhost or not c.keys.admin_exists()


def _bad_key(request: Request) -> HTTPException:
    # Guessing keys: a few wrong ones a minute per client, then 429.
    try:
        take("bad_key", client_ip(request), 20, 60)
    except RateLimited as exc:
        return HTTPException(429, str(exc), headers={"Retry-After": str(exc.wait)})
    return HTTPException(401, "unknown API key")


def scope(name: str | None) -> Callable[[Request], Any]:
    """A dependency: the caller may do *name* (None: the person's own routes: settings,
    keys, webhooks, backup; never an app key).

    Who may do what:

    * an app key (X-Api-Key / Bearer): its scopes (any data scope may read; an
      ``apps:register``-only key may only register), never *None*;
    * the admin key, or a web session made from it: everything;
    * no key, from this machine itself: everything during setup, and afterwards while
      ``server.trust_localhost`` is on;
    * anyone else: 401.
    """

    def check(request: Request) -> dict[str, Any] | None:
        c = core()
        key = presented_key(request)
        request.state.app_name = None
        if key:
            who = c.keys.check(key)
            if who is None:
                if c.keys.is_admin(key):  # MARCARR_ADMIN_KEY
                    return None
                raise _bad_key(request)
            if who["admin"]:
                return None
            if name is None:
                raise HTTPException(403, "this needs the Marcarr web page (or the admin key), "
                                         "not an app key")
            may_read = bool(DATA_SCOPES & set(who["scopes"]))
            if name not in who["scopes"] and not (name == "read" and may_read):
                raise HTTPException(403, f"this key may not {name}")
            request.state.app_name = who["name"]
            return who
        if has_session(request) or local_open(request):
            return None
        raise HTTPException(401, NEEDS_SIGN_IN if c.keys.admin_exists() else NEEDS_SETUP)

    return check


READ = Depends(scope("read"))
PROPOSE = Depends(scope("propose"))
REVIEW = Depends(scope("review"))
RUN = Depends(scope("run"))
UI = Depends(scope(None))
REGISTER_APP = Depends(scope(REGISTER))

# Rate limits per client, for calls that start real work, spend money or mint keys.
KEYS_LIMIT = Depends(rate_limit("keys", 10, 60))
TEST_LIMIT = Depends(rate_limit("test", 20, 60))
AI_TEST_LIMIT = Depends(rate_limit("ai_test", 6, 60))
MEDIA_LIMIT = Depends(rate_limit("media", 600, 60))  # a video page shows a still per scene
CLIP_LIMIT = Depends(rate_limit("clip", 60, 60))
AUTH_LIMIT = Depends(rate_limit("auth", 10, 60))


def source_of(request: Request, default: str = "person") -> str:
    """Who is making a change: the app's name for a key, else a person."""
    name = getattr(request.state, "app_name", None)
    if not name:  # no key: a client may still say what it is (the MCP server does)
        name = request.headers.get("X-Marcarr-Client", "").strip()[:40] or None
    return (name or default).lower()


# -- media files ---------------------------------------------------------------------
_locks: dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()


def cache_path(kind: str, *parts: Any, ext: str = "jpg") -> Path:
    raw = "|".join(str(x) for x in parts)
    digest = hashlib.sha256(raw.encode()).hexdigest()[:24]
    out = core().data_dir / "cache" / kind / f"{digest}.{ext}"
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def once(path: Path, make: Callable[[Path], None]) -> Path:
    """Make a cached file at most once at a time."""
    with _locks_lock:
        lock = _locks.setdefault(str(path), threading.Lock())
    with lock:
        if not path.is_file():
            make(path)
    return path


def video_file(vid: str) -> tuple[dict[str, Any], str]:
    v = core().store.video(vid)
    if not Path(v["path"]).is_file():
        raise NotFoundError("the video file is not on disk")
    return v, v["path"]


def frame_file(vid: str, t: float, height: int = 240) -> Path:
    from prompture.media.understand import extract_frame

    v, path = video_file(vid)
    height = max(90, min(int(height), 1080))
    t = max(0.0, round(float(t), 2))
    out = cache_path("frames", v["content_key"], t, height)

    def make(p: Path) -> None:
        tmp = p.with_suffix(".part")
        tmp.write_bytes(extract_frame(path, t, height=height))
        tmp.replace(p)

    return once(out, make)


MAX_CLIP = 300.0


def clip_file(vid: str, a: float, b: float) -> Path:
    v, path = video_file(vid)
    if b <= a:
        raise MarcarrError("the clip must end after it starts")
    b = min(b, a + MAX_CLIP)
    out = cache_path("clips", v["content_key"], round(a, 2), round(b, 2), ext="mp4")
    ffmpeg = core().cfg.ffmpeg.binary

    def make(p: Path) -> None:
        tmp = p.with_suffix(".tmp.mp4")
        proc = subprocess.run(  # noqa: S603 - argv list
            [ffmpeg, "-v", "error", "-nostdin", "-y", "-ss", f"{a:.3f}", "-i", path, "-t",
             f"{b - a:.3f}", "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale=-2:480",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-ac", "2", "-b:a", "128k", "-sn", "-movflags", "+faststart",
             str(tmp)], capture_output=True, timeout=900, check=False)
        if proc.returncode:
            tmp.unlink(missing_ok=True)
            raise MarcarrError("could not cut the clip: "
                               + (proc.stderr or b"").decode("utf-8", "replace")[-300:])
        tmp.replace(p)

    return once(out, make)


def fetch_image(url: str, kind: str, headers: dict[str, str] | None = None) -> Path | None:
    """An image from the network, cached on disk (None when it can't be had)."""
    out = cache_path(kind, url)
    if out.is_file():
        return out
    try:
        check_url(url, allow=core().cfg.server.outbound_allow, resolve_host=True, what="photo address")
        r = core().session.get(url, timeout=20, headers=headers or {}, allow_redirects=False)
    except Exception:  # noqa: BLE001 - no image (or an address we won't call) is not an error
        return None
    if r.status_code != 200 or not r.headers.get("Content-Type", "").startswith("image/"):
        return None
    out.write_bytes(r.content)
    return out

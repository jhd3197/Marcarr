"""Signing in: the setup screen's admin key, the web session cookie, signing out.

The session cookie (``marcarr_session``) holds an HMAC-signed expiry, never the key.
It is HttpOnly and SameSite=Strict; together with the request guard's cross-site
blocking (Origin / Sec-Fetch-Site) that is the CSRF defence. Renewing the admin key
signs every session out.
"""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request, Response

from ..auth import SESSION_DAYS
from ..common.security import client_ip, in_networks, is_local, trusted_proxies
from .common import AUTH_LIMIT, SESSION_COOKIE, UI, core, has_session, local_open, presented_key

router = APIRouter()


def _https(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    peer = request.client.host if request.client else ""
    return in_networks(peer, trusted_proxies()) and request.headers.get("x-forwarded-proto", "") == "https"


def _set_session(request: Request, response: Response) -> None:
    response.set_cookie(SESSION_COOKIE, core().keys.new_session(), max_age=SESSION_DAYS * 86400,
                        httponly=True, samesite="strict", secure=_https(request), path="/")


@router.get("/auth/state")
def state(request: Request) -> dict[str, Any]:
    """What the web page should show: the app, a sign-in box or the setup screen."""
    c = core()
    admin = c.keys.admin_exists()
    signed_in = has_session(request)
    key = ""
    try:
        key = presented_key(request)
    except HTTPException:
        pass
    if key and c.keys.is_admin(key):
        signed_in = True
    local = is_local(request)
    return {
        "setup_done": admin,            # an admin key exists
        "signed_in": signed_in,         # a valid session (or the admin key itself)
        "local": local,                 # this machine itself, not through a proxy
        "open": local_open(request),    # usable without signing in
        "admin_from_env": bool(c.keys.env_admin_key()),
        "trust_localhost": c.cfg.server.trust_localhost,
    }


@router.post("/auth/setup", dependencies=[AUTH_LIMIT])
def setup(request: Request, response: Response,
          body: dict[str, Any] = Body(default={})) -> dict[str, Any]:  # noqa: B008
    """Make the first admin key (shown once) and sign this browser in. Only while there is
    none, and only from this machine or with the setup code printed in the log."""
    c = core()
    if c.keys.admin_exists():
        raise HTTPException(409, "Marcarr already has an admin key: sign in with it")
    if not is_local(request):
        code = str(body.get("code") or "").strip().upper()
        if not code or not hmac.compare_digest(code.encode(), c.setup_code.encode()):
            raise HTTPException(403, "Wrong setup code. It is printed in Marcarr's log when it "
                                     "starts (docker logs <container>).")
    made = c.keys.make_admin()
    _set_session(request, response)
    c.log_auth(f"admin key made on the setup screen from {client_ip(request)}")
    return {"key": made["key"], "id": made["id"]}


@router.post("/auth/login", dependencies=[AUTH_LIMIT])
def login(request: Request, response: Response,
          body: dict[str, Any] = Body(...)) -> dict[str, Any]:  # noqa: B008
    key = str(body.get("key") or "").strip()
    if not key or not core().keys.is_admin(key):
        raise HTTPException(401, "That is not the admin key")
    _set_session(request, response)
    return {"ok": True}


@router.post("/auth/logout")
def logout(response: Response) -> dict[str, Any]:
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="strict")
    return {"ok": True}


@router.post("/auth/admin-key", dependencies=[UI, AUTH_LIMIT])
def renew_admin_key(request: Request, response: Response) -> dict[str, Any]:
    """A new admin key, shown once. The old one and every other session stop working;
    this browser stays signed in."""
    c = core()
    made = c.keys.make_admin()
    _set_session(request, response)
    c.log_auth(f"admin key renewed from {client_ip(request)}")
    return {"key": made["key"], "id": made["id"]}

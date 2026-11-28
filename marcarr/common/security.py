"""Request guards: Host check, cross-site blocking, security headers, rate limits.

Ported from FansCut's ``fanscut/security.py``; shared, so FansCut and Doblarr can
use the same guard. Needs only FastAPI (no numpy, Pillow or Prompture).

- **Host check (DNS rebinding).** A web page can point its own domain at
  127.0.0.1 and then call this API "same-origin". Only Host names that cannot be
  a stranger's domain are served by default: loopback, IP literals in private,
  loopback or link-local ranges, single-label names (``marcarr``, ``nas``: Docker
  service names, LAN hosts) and LAN suffixes (``.local``, ``.lan``,
  ``.home.arpa``, ``.internal``, ``.localdomain``). Anything else (a public
  domain behind a reverse proxy, a public IP) must be listed in
  ``server.allowed_hosts`` or ``MARCARR_ALLOWED_HOSTS`` (comma-separated, ``*``
  allows any).
- **Cross-site blocking.** A state-changing request a browser marks as coming
  from another site (``Sec-Fetch-Site: cross-site``, or an ``Origin`` that is not
  this host) is refused, so a page you visit cannot POST to your Marcarr. Tools
  that send no Origin (curl, Plex, the MCP server, other apps) are unaffected.
  This is also the CSRF defence for the UI's session cookie.
- **Security headers.** nosniff, no framing, same-origin referrers.
- **Rate limits.** Per-client token buckets for endpoints that start real work,
  spend money or check keys.
"""

from __future__ import annotations

import ipaddress
import os
import threading
import time
from collections.abc import Callable, Iterable
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
LOOPBACK_NAMES = frozenset({"localhost", "localhost.localdomain", "ip6-localhost"})
LAN_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal", ".localdomain", ".localhost")
ENV_ALLOWED_HOSTS = "MARCARR_ALLOWED_HOSTS"
ENV_TRUSTED_PROXIES = "MARCARR_TRUSTED_PROXIES"
FORWARD_HEADERS = ("x-forwarded-for", "x-real-ip", "forwarded")


def hostname(host_header: str) -> str:
    """The name part of a Host header, lower case, without port or brackets."""
    h = (host_header or "").strip().lower().rstrip(".")
    if h.startswith("["):  # [::1]:7470
        return h[1:].split("]", 1)[0]
    if h.count(":") == 1:  # name:port (a bare IPv6 address has several colons)
        h = h.rsplit(":", 1)[0]
    return h.rstrip(".")


def _ip(name: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(name)
    except ValueError:
        return None


def is_loopback_name(name: str) -> bool:
    if name in LOOPBACK_NAMES:
        return True
    ip = _ip(name)
    return bool(ip and ip.is_loopback)


def is_lan_name(name: str) -> bool:
    """True for names a stranger's DNS cannot hand out: loopback, private IPs,
    single-label names and LAN suffixes."""
    if not name:
        return False
    if is_loopback_name(name):
        return True
    ip = _ip(name)
    if ip is not None:
        return ip.is_private or ip.is_loopback or ip.is_link_local
    if "." not in name:
        return True
    return name.endswith(LAN_SUFFIXES)


def env_allowed_hosts() -> list[str]:
    raw = os.environ.get(ENV_ALLOWED_HOSTS, "")
    return [h.strip() for h in raw.split(",") if h.strip()]


def host_allowed(host_header: str, allowed: Iterable[str] = ()) -> bool:
    """Is a request with this Host header ours to serve?"""
    name = hostname(host_header)
    if not name:
        return False
    names = {hostname(a) if a.strip() != "*" else "*" for a in allowed if a and a.strip()}
    if "*" in names or name in names:
        return True
    # ".example.com" in the list allows every subdomain of example.com
    if any(n.startswith(".") and (name.endswith(n) or name == n[1:]) for n in names):
        return True
    return is_lan_name(name)


def cross_site(headers: dict[str, str]) -> bool:
    """True when a browser says this request comes from another site."""
    if headers.get("sec-fetch-site", "") == "cross-site":
        return True
    origin = headers.get("origin", "")
    if not origin:
        return False
    if origin == "null":
        return True
    return urlsplit(origin).netloc.lower() != headers.get("host", "").lower()


SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"same-origin"),
    (b"content-security-policy", b"frame-ancestors 'none'"),
)


def _json(status: int, detail: str, code: str) -> tuple[int, bytes]:
    import json

    return status, json.dumps({"detail": detail, "code": code}).encode()


class GuardMiddleware:
    """Pure ASGI middleware: Host check, cross-site blocking, security headers.

    ``get_allowed`` returns the configured allowed hosts on every request, so a
    settings change applies without a restart.
    """

    def __init__(self, app: Any, get_allowed: Callable[[], Iterable[str]]):
        self.app = app
        self.get_allowed = get_allowed

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                   for k, v in scope.get("headers") or []}
        refused: tuple[int, bytes] | None = None
        if not host_allowed(headers.get("host", ""), [*self.get_allowed(), *env_allowed_hosts()]):
            refused = _json(421, "Unknown Host header. Add this host name to server.allowed_hosts "
                                 f"in config.yaml or to the {ENV_ALLOWED_HOSTS} environment "
                                 "variable.", "bad_host")
        elif scope.get("method", "GET") not in SAFE_METHODS and cross_site(headers):
            refused = _json(403, "cross-site request refused", "cross_site")
        if refused is not None:
            status, body = refused
            await send({"type": "http.response.start", "status": status, "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()), *SECURITY_HEADERS]})
            await send({"type": "http.response.body", "body": body})
            return

        async def send_with_headers(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                have = {k.lower() for k, _ in message.get("headers") or []}
                message["headers"] = [*(message.get("headers") or []),
                                      *(h for h in SECURITY_HEADERS if h[0] not in have)]
            await send(message)

        await self.app(scope, receive, send_with_headers)


# -- rate limits ---------------------------------------------------------------
class RateLimited(Exception):
    def __init__(self, wait: int):
        super().__init__(f"too many requests; try again in {wait}s")
        self.wait = wait


class _Bucket:
    __slots__ = ("stamp", "tokens")

    def __init__(self, tokens: float, stamp: float):
        self.tokens, self.stamp = tokens, stamp


_buckets: dict[tuple[str, str], _Bucket] = {}
_lock = threading.Lock()
MAX_BUCKETS = 10_000


def take(name: str, who: str, burst: int, per_seconds: float) -> None:
    """Spend one token from (name, who)'s bucket, or raise RateLimited."""
    rate = burst / per_seconds
    now = time.monotonic()
    with _lock:
        b = _buckets.get((name, who))
        if b is None:
            if len(_buckets) >= MAX_BUCKETS:  # many clients: forget the idle ones
                _buckets.clear()
            b = _buckets[(name, who)] = _Bucket(float(burst), now)
        b.tokens = min(float(burst), b.tokens + (now - b.stamp) * rate)
        b.stamp = now
        if b.tokens < 1:
            raise RateLimited(int((1 - b.tokens) / rate) + 1)
        b.tokens -= 1


def rate_limit(name: str, burst: int, per_seconds: float) -> Callable[..., None]:
    """A FastAPI dependency: at most `burst` calls per `per_seconds` for each client."""

    def check(request: Request) -> None:
        try:
            take(name, client_ip(request), burst, per_seconds)
        except RateLimited as exc:
            raise HTTPException(429, str(exc), headers={"Retry-After": str(exc.wait)}) from exc

    return check


# -- who is calling ---------------------------------------------------------------
_trusted: tuple[str, ...] = ()


def set_trusted_proxies(proxies: Iterable[str]) -> None:
    """Reverse proxies (IPs or CIDRs) whose X-Forwarded-For is believed."""
    global _trusted
    _trusted = tuple(p.strip() for p in proxies if p and p.strip())


def trusted_proxies() -> list[str]:
    env = [p.strip() for p in os.environ.get(ENV_TRUSTED_PROXIES, "").split(",") if p.strip()]
    return [*_trusted, *env]


def in_networks(addr: str, nets: Iterable[str]) -> bool:
    ip = _ip(addr)
    if ip is None:
        return False
    for n in nets:
        try:
            if ip in ipaddress.ip_network(n, strict=False):
                return True
        except ValueError:
            continue
    return False


def client_ip(request: Request) -> str:
    """The caller's address: the peer, or, when the peer is a trusted proxy, the last
    address in X-Forwarded-For (or X-Real-IP) that is not a trusted proxy."""
    peer = request.client.host if request.client else "?"
    trusted = trusted_proxies()
    if not trusted or not in_networks(peer, trusted):
        return peer
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    for h in reversed(hops):
        if not in_networks(h, trusted):
            return h
    real = request.headers.get("x-real-ip", "").strip()
    return real or (hops[0] if hops else peer)


def is_local(request: Request) -> bool:
    """Does the request come from this machine itself (loopback), not through a proxy?

    A loopback peer that sends forwarding headers is a reverse proxy on this machine,
    passing on someone else's request: it is not local unless it is a trusted proxy
    and the address it forwards is loopback."""
    peer = request.client.host if request.client else ""
    forwarded = any(request.headers.get(h) for h in FORWARD_HEADERS)
    if forwarded and not in_networks(peer, trusted_proxies()):
        return False
    addr = client_ip(request)
    if addr == "testclient":  # Starlette's TestClient
        return True
    return is_loopback_name(addr)


def reset_rate_limits() -> None:
    with _lock:
        _buckets.clear()

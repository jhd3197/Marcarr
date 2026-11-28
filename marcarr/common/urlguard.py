"""Outgoing URL checks against SSRF.

Marcarr calls addresses people type in: webhooks, the Plex server, an AI endpoint,
cast photos. LAN and loopback addresses are normal for a self-hosted app (FansCut
on the same box, Plex on the NAS), so they are allowed. What is refused unless
explicitly allowed:

- link-local addresses (169.254.0.0/16, fe80::/10), where cloud metadata services
  live (169.254.169.254, fd00:ec2::254) and nothing a person means to call does;
- cloud metadata names (metadata.google.internal, metadata.azure.com...) and
  Alibaba's 100.100.100.200;
- unspecified, multicast, broadcast and reserved addresses;
- schemes other than http and https.

``check_url(url)`` looks at the URL as written; ``resolve=True`` also resolves the
host name and checks every address it points at (just before a call, so a name
that later moves to a metadata IP is caught). ``allow`` lists host names, IPs or
CIDRs that skip the address rules (``server.outbound_allow`` in config.yaml,
``MARCARR_OUTBOUND_ALLOW``).
"""

from __future__ import annotations

import ipaddress
import os
import socket
from collections.abc import Iterable
from urllib.parse import urlsplit

from .errors import MarcarrError

ENV_ALLOW = "MARCARR_OUTBOUND_ALLOW"
METADATA_NAMES = frozenset({
    "metadata", "metadata.google.internal", "metadata.goog", "metadata.azure.com",
    "instance-data", "instance-data.ec2.internal",
})
METADATA_IPS = frozenset({
    ipaddress.ip_address("169.254.169.254"), ipaddress.ip_address("169.254.170.2"),
    ipaddress.ip_address("100.100.100.200"), ipaddress.ip_address("fd00:ec2::254"),
})
IP = ipaddress.IPv4Address | ipaddress.IPv6Address


class UnsafeURL(MarcarrError):
    """An outgoing address Marcarr will not call."""


def env_allow() -> list[str]:
    return [x.strip() for x in os.environ.get(ENV_ALLOW, "").split(",") if x.strip()]


def _allowed(host: str, ips: Iterable[IP], allow: Iterable[str]) -> bool:
    ips = list(ips)
    for a in allow:
        a = a.strip().lower()
        if not a:
            continue
        if a == host:
            return True
        try:
            net = ipaddress.ip_network(a, strict=False)
        except ValueError:
            continue
        if ips and all(ip in net for ip in ips):
            return True
    return False


def ip_problem(ip: IP) -> str | None:
    """Why an address may not be called, or None."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip in METADATA_IPS:
        return "a cloud metadata address"
    if ip.is_link_local:
        return "a link-local address"
    if ip.is_unspecified:
        return "an unspecified address"
    if ip.is_multicast:
        return "a multicast address"
    if isinstance(ip, ipaddress.IPv4Address) and ip == ipaddress.IPv4Address("255.255.255.255"):
        return "the broadcast address"
    if ip.is_reserved and not ip.is_private:
        return "a reserved address"
    return None


def resolve(host: str, port: int | None = None) -> list[IP]:
    try:
        infos = socket.getaddrinfo(host, port or 80, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError):
        return []
    out: list[IP] = []
    for info in infos:
        try:
            out.append(ipaddress.ip_address(str(info[4][0]).split("%", 1)[0]))
        except ValueError:
            continue
    return out


def check_url(url: str, *, allow: Iterable[str] = (), resolve_host: bool = False,
              what: str = "address") -> str:
    """The URL, stripped, or UnsafeURL saying why Marcarr will not call it."""
    u = (url or "").strip()
    try:
        parts = urlsplit(u)
        port = parts.port
    except ValueError as exc:
        raise UnsafeURL(f"the {what} is not a valid URL") from exc
    if parts.scheme not in ("http", "https"):
        raise UnsafeURL(f"the {what} must start with http:// or https://")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise UnsafeURL(f"the {what} has no host name")
    if parts.username or parts.password:
        raise UnsafeURL(f"the {what} may not carry a user name or password")
    allow = [*allow, *env_allow()]
    try:
        literal: IP | None = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is None and host in METADATA_NAMES and not _allowed(host, [], allow):
        raise UnsafeURL(f"the {what} points at a cloud metadata service")
    ips = [literal] if literal is not None else (resolve(host, port) if resolve_host else [])
    if _allowed(host, ips, allow):
        return u
    for ip in ips:
        why = ip_problem(ip)
        if why:
            shown = host if literal is not None else f"{host} ({ip})"
            raise UnsafeURL(f"the {what} {shown} is {why}; Marcarr does not call those unless "
                            f"it is listed in server.outbound_allow or {ENV_ALLOW}")
    return u

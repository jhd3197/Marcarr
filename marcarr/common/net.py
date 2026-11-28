"""The outbound proxy for an app's HTTP sessions.

Self-hosted apps call two kinds of servers: ones on the LAN (Plex, Sonarr, Radarr,
another *arr app on the same box) and ones on the internet (TMDB, GitHub, AI
providers). A proxy is usually meant for the second kind only, so local targets
skip it by default.

    network = NetworkCfg(proxy="http://proxy:3128")       # or MYAPP_PROXY in the env
    apply_proxy(session, network, "http://plex:32400")      # LAN: goes direct
    apply_proxy(session, network)                           # internet calls: via the proxy

A configured proxy wins over HTTP(S)_PROXY in the environment. With none set, a
session keeps requests' usual behaviour (HTTP(S)_PROXY and NO_PROXY apply), except
that a local target skips them too when bypass_local is on."""

from __future__ import annotations

import ipaddress
import os
from typing import Any
from urllib.parse import urlsplit

import requests
from pydantic import BaseModel

from .config import Secret

LOCAL_SUFFIXES = (".local", ".lan", ".home", ".internal", ".localdomain", ".home.arpa")


class NetworkCfg(BaseModel):
    """A config section apps can embed (``network: NetworkCfg``)."""

    # Outbound HTTP(S) proxy, e.g. http://proxy:3128. A secret: it may carry a login
    # (http://user:pass@proxy:3128), so it is masked and kept out of logs.
    proxy: str = Secret()
    proxy_bypass_local: bool = True  # LAN and loopback servers skip the proxy


def is_local(url: str) -> bool:
    """True for loopback, private (LAN) and link-local hosts, and bare names like
    'sonarr' (Docker service names, NAS host names). No DNS lookup is made."""
    try:
        host = urlsplit(url if "://" in url else "http://" + url).hostname or ""
    except ValueError:
        return False
    if not host:
        return False
    if host == "localhost" or "." not in host:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host.endswith(LOCAL_SUFFIXES)
    return ip.is_private or ip.is_loopback or ip.is_link_local


def _settings(network: Any, bypass_local: bool | None) -> tuple[str, bool]:
    if network is None or isinstance(network, str):
        proxy = (network or "").strip()
        bypass = True
    else:
        proxy = str(getattr(network, "proxy", "") or "").strip()
        bypass = bool(getattr(network, "proxy_bypass_local", True))
    return proxy, bypass if bypass_local is None else bypass_local


def proxies_for(network: Any, url: str = "", *, bypass_local: bool | None = None
                ) -> dict[str, str] | None:
    """The `proxies` mapping for one call: {} for a bypassed local target (direct),
    the proxy for everything else, or None when no proxy is set (requests decides)."""
    proxy, bypass = _settings(network, bypass_local)
    if bypass and url and is_local(url):
        return {}
    return {"http": proxy, "https": proxy} if proxy else None


def apply_proxy(session: requests.Session, network: Any, url: str = "", *,
                bypass_local: bool | None = None) -> None:
    """Point a session at the proxy, unless its target is local and bypassed.

    `network` is a proxy URL, or an object with ``proxy`` and ``proxy_bypass_local``
    (NetworkCfg, or an app's own section). `url` is the server the session talks
    to; leave it empty for a session used for internet calls."""
    want = proxies_for(network, url, bypass_local=bypass_local)
    if want == {}:
        session.trust_env = False  # no HTTP(S)_PROXY from the environment either
        session.proxies = {}
    elif want:
        # requests lets HTTP(S)_PROXY from the environment win over session.proxies;
        # the configured proxy is the more specific choice, so the environment is
        # switched off and only its CA bundle setting is carried over.
        session.trust_env = False
        session.proxies = want
        bundle = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("CURL_CA_BUNDLE")
        if bundle and session.verify is True:
            session.verify = bundle
    else:
        session.trust_env = True
        session.proxies = {}

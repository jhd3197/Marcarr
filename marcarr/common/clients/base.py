"""Shared HTTP base for the Plex and *arr clients: session, every verb, per-call timeouts,
retry on transient errors, typed errors (AuthError, ForbiddenError, ...)."""

from __future__ import annotations

import time
from typing import Any, Literal

import requests

from ..errors import ClientConnectError, ClientError, ClientTimeoutError, error_for_status
from ..net import apply_proxy

MAX_IMAGE = 20_000_000  # bytes; a bigger "poster" is not one
IDEMPOTENT = frozenset({"GET", "HEAD", "PUT", "DELETE", "OPTIONS"})
Expect = Literal["json", "bytes", "text", "response", "none"]


def is_transient(exc: ClientError) -> bool:
    """Worth trying again: unreachable, timed out, rate limited or a server error."""
    return exc.status is None or exc.status == 429 or exc.status >= 500


def read_capped(resp: requests.Response, limit: int) -> bytes | None:
    """The body of a streamed response, or None once it passes `limit` bytes."""
    declared = resp.headers.get("Content-Length", "")
    if declared.isdigit() and int(declared) > limit:
        return None
    buf = bytearray()
    for chunk in resp.iter_content(1 << 16):
        buf += chunk
        if len(buf) > limit:
            return None
    return bytes(buf)


class BaseClient:
    service = "service"
    max_retries = 2
    backoff = 0.5
    max_wait = 30.0

    def __init__(self, base_url: str, timeout: float = 30, headers: dict[str, str] | None = None,
                 *, network: Any = None):
        """`network`: a proxy URL or a NetworkCfg-like object (see marcarr.common.net);
        a local server skips the proxy unless proxy_bypass_local is off."""
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        if headers:
            self.session.headers.update(headers)
        if network is not None:
            apply_proxy(self.session, network, self.base_url)

    def get_image(self, path: str, params: dict[str, Any] | None = None) -> bytes | None:
        """An image's bytes, or None when the server has none (no retries: art is optional).

        Raises ClientError when the server could not be asked (down, timeout, 5xx,
        429): that is not "no art", and callers must not remember it as such."""
        try:
            resp = self.session.get(f"{self.base_url}{path}", params=params, timeout=self.timeout,
                                    headers={"Accept": "image/*"}, stream=True)
        except requests.Timeout as exc:
            raise ClientTimeoutError(f"{self.service} unreachable: {exc.__class__.__name__}") from exc
        except requests.RequestException as exc:
            raise ClientConnectError(f"{self.service} unreachable: {exc.__class__.__name__}") from exc
        with resp:
            if resp.status_code == 429 or resp.status_code >= 500:
                raise self._error(resp, "GET")
            ctype = resp.headers.get("Content-Type", "")
            if resp.status_code != 200 or not ctype.startswith("image/"):
                return None
            return read_capped(resp, MAX_IMAGE) or None

    # -- requests --------------------------------------------------------------------
    def _error(self, resp: requests.Response, method: str) -> ClientError:
        status = resp.status_code
        if status == 401:
            msg = f"{self.service} rejected the credentials"
        elif status == 403:
            msg = (f"{self.service} refused the request (HTTP 403): the credentials were "
                   "accepted but may not do this")
        else:
            msg = f"{self.service} returned HTTP {status}"
        return error_for_status(msg, status, resp.headers.get("Retry-After"))

    def _send(self, method: str, path: str, *, params: Any = None, json: Any = None,
              data: Any = None, headers: dict[str, str] | None = None,
              timeout: float | None = None, expect: Expect = "json") -> Any:
        url = f"{self.base_url}{path}"
        wait = self.timeout if timeout is None else timeout
        try:
            resp = self.session.request(method, url, params=params, json=json, data=data,
                                        headers=headers, timeout=wait)
        except requests.Timeout as exc:
            raise ClientTimeoutError(
                f"{self.service} unreachable: {exc.__class__.__name__} "
                f"(no answer within {wait:g} s)") from exc
        except requests.RequestException as exc:
            raise ClientConnectError(
                f"{self.service} unreachable: {exc.__class__.__name__}") from exc
        if resp.status_code >= 400:
            raise self._error(resp, method)
        if expect == "response":
            return resp
        if expect == "none":
            return None
        if expect == "bytes":
            return resp.content
        if expect == "text":
            return resp.text
        if not resp.content:
            return {}
        try:
            return resp.json()
        except ValueError as exc:
            raise ClientError(f"{self.service} sent a non-JSON reply", resp.status_code) from exc

    def request(self, method: str, path: str, *, params: Any = None, json: Any = None,
                data: Any = None, headers: dict[str, str] | None = None,
                timeout: float | None = None, expect: Expect = "json",
                retry: bool | None = None) -> Any:
        """One call to the service; `path` is relative to base_url.

        expect: "json" (the parsed body; an empty body is {}), "bytes", "text",
        "response" (the requests.Response) or "none". timeout: seconds for this call
        (default: the client's). Transient failures (unreachable, timeout, 429, 5xx) are
        retried with backoff, honouring Retry-After up to max_wait; by default only for
        idempotent verbs (GET, HEAD, PUT, DELETE, OPTIONS), so a POST is never sent twice
        unless retry=True. Raises the typed ClientError subclasses (AuthError on 401,
        ForbiddenError on 403, RemoteNotFoundError, RateLimitedError, ServerError,
        ClientConnectError, ClientTimeoutError)."""
        method = method.upper()
        if retry is None:
            retry = method in IDEMPOTENT
        tries = self.max_retries + 1 if retry else 1
        for attempt in range(tries):
            try:
                return self._send(method, path, params=params, json=json, data=data,
                                  headers=headers, timeout=timeout, expect=expect)
            except ClientError as exc:
                if not is_transient(exc) or attempt == tries - 1:
                    raise
                delay = self.backoff * 2**attempt
                if exc.retry_after and exc.retry_after.isdigit():
                    delay = max(delay, float(exc.retry_after))
                time.sleep(min(delay, self.max_wait))
        raise AssertionError("unreachable")  # pragma: no cover

    def get(self, path: str, params: Any = None, *, timeout: float | None = None,
            **kw: Any) -> Any:
        return self.request("GET", path, params=params, timeout=timeout, **kw)

    def head(self, path: str, params: Any = None, *, timeout: float | None = None,
             **kw: Any) -> Any:
        kw.setdefault("expect", "response")
        return self.request("HEAD", path, params=params, timeout=timeout, **kw)

    def post(self, path: str, *, timeout: float | None = None, **kw: Any) -> Any:
        return self.request("POST", path, timeout=timeout, **kw)

    def put(self, path: str, *, timeout: float | None = None, **kw: Any) -> Any:
        return self.request("PUT", path, timeout=timeout, **kw)

    def patch(self, path: str, *, timeout: float | None = None, **kw: Any) -> Any:
        return self.request("PATCH", path, timeout=timeout, **kw)

    def delete(self, path: str, *, timeout: float | None = None, **kw: Any) -> Any:
        return self.request("DELETE", path, timeout=timeout, **kw)

    def _get(self, path: str, params: dict[str, Any] | None = None,
             timeout: float | None = None) -> Any:
        """GET and parse JSON, with retries (kept for older callers; same as get())."""
        return self.request("GET", path, params=params, timeout=timeout)


class ArrClient(BaseClient):
    """What Sonarr and Radarr share: the v3 API key header, status, tags and profiles."""

    service = "arr"

    def __init__(self, base_url: str, api_key: str, timeout: float = 30, *, network: Any = None):
        super().__init__(base_url, timeout, {"X-Api-Key": api_key}, network=network)

    def system_status(self) -> dict[str, Any]:
        return self._get("/api/v3/system/status")

    def tags(self) -> list[dict[str, Any]]:
        return [{"id": t.get("id"), "label": t.get("label", "")}
                for t in self._get("/api/v3/tag") or []]

    def quality_profiles(self) -> list[dict[str, Any]]:
        return [{"id": q.get("id"), "name": q.get("name", "")}
                for q in self._get("/api/v3/qualityprofile") or []]

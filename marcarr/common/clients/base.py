"""Shared HTTP base for the Plex and *arr clients: session, every verb, per-call timeouts,
retry on transient errors, typed errors (AuthError, ForbiddenError, ...)."""

from __future__ import annotations

import inspect
import logging
import time
from collections.abc import Callable, Mapping
from typing import Any, Literal

import requests

from ..errors import ClientConnectError, ClientError, ClientTimeoutError, error_for_status
from ..net import apply_proxy

log = logging.getLogger("marcarr.common.clients")

MAX_IMAGE = 20_000_000  # bytes; a bigger "poster" is not one
IDEMPOTENT = frozenset({"GET", "HEAD", "PUT", "DELETE", "OPTIONS"})
Expect = Literal["json", "bytes", "text", "response", "none"]


def is_transient(exc: ClientError) -> bool:
    """Worth trying again: unreachable, timed out, rate limited or a server error."""
    return exc.status is None or exc.status == 429 or exc.status >= 500


def _one_line(text: object) -> str:
    """For a log line: no line breaks, so a value cannot forge another entry."""
    return str(text).replace("\r", " ").replace("\n", " ")


def _file_positions(files: Any) -> list[tuple[Any, int]]:
    """The file objects in a `files=` argument (a dict or a list of pairs, whose values are
    a file, bytes or a (name, file, type...) tuple) with where each one is now."""
    found: list[tuple[Any, int]] = []
    items = files.values() if isinstance(files, dict) else [v for _, v in files or []]
    for v in items:
        f = v[1] if isinstance(v, tuple | list) and len(v) > 1 else v
        if hasattr(f, "seek") and hasattr(f, "tell"):
            try:
                found.append((f, f.tell()))
            except (OSError, ValueError):
                continue
    return found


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



def _call_on_retry(hook: Callable[..., Any], exc: ClientError, attempt: int, delay: float,
                   method: str, path: str) -> None:
    """Call on_retry(error, attempt, delay) or, when the callback takes them, also
    (method, path). A three-argument callback is unchanged."""
    extra = False
    try:
        params = list(inspect.signature(hook).parameters.values())
        positional = [p for p in params
                      if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        extra = (len(positional) >= 5
                 or any(p.kind == p.VAR_POSITIONAL for p in params)
                 or any(p.name in {"method", "path"} and p.kind == p.KEYWORD_ONLY
                        for p in params))
    except (TypeError, ValueError):
        extra = False
    if extra:
        hook(exc, attempt, delay, method, path)
    else:
        hook(exc, attempt, delay)


class BaseClient:
    service = "service"
    max_retries = 2
    backoff = 0.5
    max_wait = 30.0
    log_retries = True  # one WARNING line per retry (service, call, error, wait; no query)
    # called as on_retry(error, attempt, delay[, method, path]) before each retry sleep
    on_retry: Callable[..., Any] | None = None
    retry_post = False  # when True, POST is retried like an idempotent verb unless retry=False
    strict_json = False  # when True, an empty body with expect="json" raises instead of {}
    # method or (method, path-prefix) -> expect; a per-call expect= still wins
    expect_for: Mapping[str | tuple[str, str], Expect] = {}

    def __init__(self, base_url: str, timeout: float = 30, headers: dict[str, str] | None = None,
                 *, network: Any = None, retry_post: bool | None = None,
                 strict_json: bool | None = None,
                 expect_for: Mapping[str | tuple[str, str], Expect] | None = None):
        """`network`: a proxy URL or a NetworkCfg-like object (see marcarr.common.net);
        a local server skips the proxy unless proxy_bypass_local is off.

        retry_post/strict_json/expect_for override the class attributes for this instance."""
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        if headers:
            self.session.headers.update(headers)
        if network is not None:
            apply_proxy(self.session, network, self.base_url)
        if retry_post is not None:
            self.retry_post = retry_post
        if strict_json is not None:
            self.strict_json = strict_json
        if expect_for is not None:
            self.expect_for = dict(expect_for)

    def _expect_for(self, method: str, path: str) -> Expect:
        """The expect= value for this call: an exact (method, path), else the longest
        (method, prefix) the path starts with, else the method, else 'json'."""
        table = getattr(self, "expect_for", None) or {}
        method = method.upper()
        path = path or ""
        if (method, path) in table:
            return table[method, path]
        best: Expect | None = None
        best_len = -1
        method_default: Expect | None = None
        for key, val in table.items():
            if isinstance(key, tuple) and len(key) == 2:
                meth, prefix = str(key[0]).upper(), str(key[1])
                if meth == method and path.startswith(prefix) and len(prefix) > best_len:
                    best, best_len = val, len(prefix)
            elif isinstance(key, str) and key.upper() == method:
                method_default = val
        if best is not None:
            return best
        if method_default is not None:
            return method_default
        return "json"

    def get_image(self, path: str, params: dict[str, Any] | None = None) -> bytes | None:
        """An image's bytes, or None when the server has none (no retries: art is optional).

        Raises ClientError when the server could not be asked (down, timeout, 5xx,
        429): that is not "no art", and callers must not remember it as such."""
        try:
            resp = self.session.get(f"{self.base_url}{path}", params=params, timeout=self.timeout,
                                    headers={"Accept": "image/*"}, stream=True)
        except requests.Timeout as exc:
            err: ClientError = ClientTimeoutError(
                f"{self.service} unreachable: {exc.__class__.__name__}")
            raise self._mapped(err, None, "GET", path) from exc
        except requests.RequestException as exc:
            err = ClientConnectError(f"{self.service} unreachable: {exc.__class__.__name__}")
            raise self._mapped(err, None, "GET", path) from exc
        with resp:
            if resp.status_code == 429 or resp.status_code >= 500:
                raise self._mapped(self._error(resp, "GET"), resp, "GET", path)
            ctype = resp.headers.get("Content-Type", "")
            if resp.status_code != 200 or not ctype.startswith("image/"):
                return None
            return read_capped(resp, MAX_IMAGE) or None

    # -- requests --------------------------------------------------------------------
    def map_error(self, exc: ClientError, resp: requests.Response | None, method: str,
                  path: str) -> ClientError:
        """Override to change every error this client raises: reword the message, read
        the service's own error body from `resp` (None when nothing came back: unreachable,
        timed out), or return an instance of your own ClientError subclass (keep the
        status and retry_after, which retrying reads). The default returns `exc`."""
        return exc

    def _mapped(self, err: ClientError, resp: requests.Response | None, method: str,
                path: str) -> ClientError:
        mapped = self.map_error(err, resp, method, path)
        if mapped is err:
            return err
        if not isinstance(mapped, ClientError):
            raise TypeError(
                f"{type(self).__name__}.map_error must return a ClientError, "
                f"not {type(mapped).__name__}"
            ) from err
        return mapped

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
              data: Any = None, files: Any = None, headers: dict[str, str] | None = None,
              timeout: float | None = None, expect: Expect = "json",
              strict: bool = False) -> Any:
        url = f"{self.base_url}{path}"
        # None or 0: the client's default. A positive number is this call only.
        wait = timeout if timeout else self.timeout
        resp: requests.Response | None = None
        try:
            try:
                resp = self.session.request(method, url, params=params, json=json, data=data,
                                            files=files, headers=headers, timeout=wait)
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
                if strict:
                    raise ClientError(f"{self.service} sent an empty reply", resp.status_code)
                return {}
            try:
                return resp.json()
            except ValueError as exc:
                raise ClientError(f"{self.service} sent a non-JSON reply",
                                  resp.status_code) from exc
        except ClientError as err:
            mapped = self._mapped(err, resp, method, path)
            if mapped is err:
                raise
            raise mapped from err.__cause__

    def request(self, method: str, path: str, *, params: Any = None, json: Any = None,
                data: Any = None, files: Any = None, headers: dict[str, str] | None = None,
                timeout: float | None = None, expect: Expect | None = None,
                retry: bool | None = None, strict_json: bool | None = None) -> Any:
        """One call to the service; `path` is relative to base_url.

        expect: "json" (the parsed body; an empty body is {}), "bytes", "text",
        "response" (the requests.Response) or "none". When omitted, `expect_for` is
        consulted (a method, or a (method, path) prefix; the longest prefix wins), then
        "json". An empty JSON body is {} unless strict_json is set on the client or this
        call. timeout: seconds for this call; None or 0 means the client's default (a
        positive number is this call only). Transient failures (unreachable, timeout, 429, 5xx) are
        retried with backoff, honouring Retry-After up to max_wait; by default only for
        idempotent verbs (GET, HEAD, PUT, DELETE, OPTIONS), so a POST is never sent twice
        unless retry=True (or the client has retry_post=True). Raises the typed ClientError
        subclasses (AuthError on 401, ForbiddenError on 403, RemoteNotFoundError,
        RateLimitedError, ServerError, ClientConnectError, ClientTimeoutError).

        files: a multipart upload, as for requests (``{"file": fh}``, ``{"file": (name, fh,
        content_type)}`` or a list of such pairs; `data` carries the other form fields).
        A POST is still sent once unless retry=True; when it is retried, file objects are
        rewound first. data=/json= with a stream is not rewound.

        Every error goes through map_error() (override it to reword or re-class errors),
        and each retry is logged at WARNING (log_retries) and passed to on_retry."""
        method = method.upper()
        if expect is None:
            expect = self._expect_for(method, path)
        if retry is None:
            retry = method in IDEMPOTENT or (method == "POST" and self.retry_post)
        strict = self.strict_json if strict_json is None else strict_json
        tries = self.max_retries + 1 if retry else 1
        start = _file_positions(files) if files and tries > 1 else []
        for attempt in range(tries):
            try:
                return self._send(method, path, params=params, json=json, data=data,
                                  files=files, headers=headers, timeout=timeout,
                                  expect=expect, strict=strict)
            except ClientError as exc:
                if not is_transient(exc) or attempt == tries - 1:
                    raise
                delay = self.backoff * 2**attempt
                if exc.retry_after and str(exc.retry_after).isdigit():
                    delay = max(delay, float(exc.retry_after))
                delay = min(delay, self.max_wait)
                if self.log_retries:
                    log.warning("%s %s %s failed (%s); retry %d of %d in %.1fs",
                                _one_line(self.service), method, _one_line(path),
                                _one_line(exc), attempt + 1, tries - 1, delay)
                if self.on_retry is not None:
                    try:
                        _call_on_retry(self.on_retry, exc, attempt + 1, delay, method, path)
                    except Exception:  # noqa: BLE001 - a hook must not break the call
                        log.exception("on_retry hook failed")
                for f, pos in start:
                    try:
                        f.seek(pos)
                    except (OSError, ValueError):
                        raise exc from None  # cannot rewind an upload: do not resend it
                time.sleep(delay)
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

    def __init__(self, base_url: str, api_key: str, timeout: float = 30, *, network: Any = None,
                 **kw: Any):
        super().__init__(base_url, timeout, {"X-Api-Key": api_key}, network=network, **kw)

    def system_status(self) -> dict[str, Any]:
        return self._get("/api/v3/system/status")

    def tags(self) -> list[dict[str, Any]]:
        return [{"id": t.get("id"), "label": t.get("label", "")}
                for t in self._get("/api/v3/tag") or []]

    def quality_profiles(self) -> list[dict[str, Any]]:
        return [{"id": q.get("id"), "name": q.get("name", "")}
                for q in self._get("/api/v3/qualityprofile") or []]

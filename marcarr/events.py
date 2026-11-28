"""Events and webhooks: other apps hear when a step finishes or a tag is kept,
instead of polling.

Each webhook names the events it wants. A call is a JSON POST signed with the
webhook's secret, sent from a small thread pool so a slow app never holds up
analysis. The last calls are kept for the API page ("Last calls", "Send again").

Headers on every call:

* ``X-Marcarr-Timestamp``: Unix seconds when it was sent.
* ``X-Marcarr-Signature-V2: sha256=<hmac(secret, "<timestamp>.<body>")>``: check it and
  refuse timestamps more than a few minutes old, so a captured call cannot be replayed
  (``marcarr.client.verify_webhook`` does both).
* ``X-Marcarr-Signature: sha256=<hmac(secret, body)>``: the first version, kept for
  receivers written against it.
* ``X-Marcarr-Event``, ``X-Marcarr-Delivery`` (the call's id).

The secret is shown once, when the webhook is made or its secret renewed. Calls never
go to link-local or cloud metadata addresses (urlguard) and do not follow redirects.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
import json
import logging
import secrets
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import requests

from .common.errors import MarcarrError, NotFoundError
from .common.net import apply_proxy
from .common.urlguard import UnsafeURL, check_url
from .db import dumps

if TYPE_CHECKING:
    from .core import Core

log = logging.getLogger("marcarr.events")

EVENTS: dict[str, str] = {
    "step.finished": "A step finished on a video",
    "video.analysed": "All seven steps are done",
    "tag.proposed": "A tag is waiting for review",
    "tag.kept": "A person kept a tag",
    "tag.dropped": "A person dropped a tag",
    "labels.written": "Labels were written to Plex",
    "cut.changed": "A cut range (footage only one cut has) was marked, kept or dropped",
    "research.finished": "A lookup of a film's cuts online finished",
}
KEEP_CALLS = 200


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


class Events:
    def __init__(self, core: Core):
        self.core = core
        self.db = core.db
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="marcarr-hook")

    # -- webhooks ----------------------------------------------------------------------
    def _hook(self, r: Any) -> dict[str, Any]:
        d = dict(r)
        d["events"] = json.loads(d["events"])
        d["enabled"] = bool(d["enabled"])
        last = self.db.one("SELECT code FROM webhook_calls WHERE webhook_id = ? ORDER BY at DESC"
                           " LIMIT 1", (d["id"],))
        d["state"] = "unused" if last is None else (
            "working" if last["code"] and 200 <= last["code"] < 300 else "failing")
        return d

    def hooks(self) -> list[dict[str, Any]]:
        return [self._hook(r) for r in self.db.query("SELECT * FROM webhooks ORDER BY created_at")]

    def hook(self, hid: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM webhooks WHERE id = ?", (hid,))
        if r is None:
            raise NotFoundError(f"webhook {hid} not found")
        return self._hook(r)

    def public(self, h: dict[str, Any]) -> dict[str, Any]:
        return {k: h[k] for k in ("id", "url", "events", "enabled", "state")}

    def add_hook(self, url: str, events: list[str]) -> dict[str, Any]:
        url = self._check(url)
        bad = [e for e in events if e not in EVENTS]
        if bad:
            raise MarcarrError(f"unknown event: {', '.join(bad)}")
        hid = uuid.uuid4().hex[:10]
        self.db.execute("INSERT INTO webhooks (id, url, events, secret, enabled, created_at)"
                        " VALUES (?,?,?,?,1,?)",
                        (hid, url, dumps(events or list(EVENTS)), secrets.token_hex(16), _now()))
        return self.hook(hid)

    def edit_hook(self, hid: str, url: str | None = None, events: list[str] | None = None,
                  enabled: bool | None = None) -> dict[str, Any]:
        self.hook(hid)
        if url is not None:
            url = self._check(url)
            self.db.execute("UPDATE webhooks SET url = ? WHERE id = ?", (url, hid))
        if events is not None:
            bad = [e for e in events if e not in EVENTS]
            if bad:
                raise MarcarrError(f"unknown event: {', '.join(bad)}")
            self.db.execute("UPDATE webhooks SET events = ? WHERE id = ?", (dumps(events), hid))
        if enabled is not None:
            self.db.execute("UPDATE webhooks SET enabled = ? WHERE id = ?", (int(enabled), hid))
        return self.hook(hid)

    def _check(self, url: str) -> str:
        try:
            return check_url(url, allow=self.core.cfg.server.outbound_allow, what="webhook URL")
        except UnsafeURL as exc:
            raise MarcarrError(str(exc)) from exc

    def renew_secret(self, hid: str) -> str:
        self.hook(hid)
        secret = secrets.token_hex(16)
        self.db.execute("UPDATE webhooks SET secret = ? WHERE id = ?", (secret, hid))
        return secret

    def delete_hook(self, hid: str) -> None:
        self.hook(hid)
        self.db.execute("DELETE FROM webhooks WHERE id = ?", (hid,))

    # -- sending -----------------------------------------------------------------------
    def emit(self, event: str, data: dict[str, Any]) -> None:
        """Send *event* to every enabled webhook that wants it (in the background)."""
        body = {"event": event, "at": _now(), **data}
        for h in self.hooks():
            if h["enabled"] and event in h["events"]:
                self.pool.submit(self._send, h, event, body)

    def post_signed(self, url: str, secret: str, event: str, body: dict[str, Any],
                    delivery: str | None = None) -> tuple[int | None, str, bytes]:
        """POST `body` to `url` signed with `secret` like every webhook call (V2 and V1
        signatures, timestamp, event and delivery headers). The URL is checked again
        (check_url, DNS resolved: a name that now points at a metadata address is
        refused) and redirects are not followed. (status or None, error, raw body)."""
        raw = json.dumps(body, separators=(",", ":")).encode()
        key = secret.encode()
        ts = str(int(time.time()))
        code, error = None, ""
        try:
            check_url(url, allow=self.core.cfg.server.outbound_allow, resolve_host=True,
                      what="webhook URL")
            headers = {
                "Content-Type": "application/json", "User-Agent": "Marcarr",
                "X-Marcarr-Event": event, "X-Marcarr-Delivery": delivery or uuid.uuid4().hex[:10],
                "X-Marcarr-Timestamp": ts,
                "X-Marcarr-Signature": "sha256=" + hmac.new(key, raw, hashlib.sha256).hexdigest(),
                "X-Marcarr-Signature-V2": "sha256=" + hmac.new(
                    key, ts.encode() + b"." + raw, hashlib.sha256).hexdigest()}
            with requests.Session() as http:  # its own session: the proxy depends on the URL
                apply_proxy(http, self.core.cfg.network, url)
                r = http.post(url, data=raw, timeout=10, allow_redirects=False,
                              headers=headers)
            code = r.status_code
            if 300 <= code < 400:
                error = "redirects are not followed: " + r.headers.get("Location", "")[:150]
            elif code >= 400:
                error = (r.text or "")[:200]
        except UnsafeURL as exc:
            error = str(exc)[:200]
        except requests.RequestException as exc:
            error = exc.__class__.__name__
        return code, error, raw

    def _send(self, h: dict[str, Any], event: str, body: dict[str, Any]) -> dict[str, Any]:
        cid = uuid.uuid4().hex[:10]
        code, error, raw = self.post_signed(h["url"], h["secret"], event, body, cid)
        self.db.execute("INSERT INTO webhook_calls (id, webhook_id, url, event, payload, at, code, error)"
                        " VALUES (?,?,?,?,?,?,?,?)",
                        (cid, h["id"], h["url"], event, raw.decode(), _now(), code, error))
        self.db.execute("DELETE FROM webhook_calls WHERE id NOT IN (SELECT id FROM webhook_calls"
                        " ORDER BY at DESC LIMIT ?)", (KEEP_CALLS,))
        if error:
            log.info("webhook %s %s: %s %s", h["url"], event, code, error)
        return self.call(cid)

    def test(self, hid: str) -> dict[str, Any]:
        h = self.hook(hid)
        event = h["events"][0] if h["events"] else "step.finished"
        return self._send(h, event, {"event": event, "at": _now(), "test": True})

    def calls(self, limit: int = 50) -> list[dict[str, Any]]:
        return [self._call(r) for r in self.db.query(
            "SELECT * FROM webhook_calls ORDER BY at DESC LIMIT ?", (limit,))]

    @staticmethod
    def _call(r: Any) -> dict[str, Any]:
        return {"id": r["id"], "webhook": r["webhook_id"], "url": r["url"], "event": r["event"],
                "at": r["at"], "code": r["code"], "error": r["error"]}

    def call(self, cid: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM webhook_calls WHERE id = ?", (cid,))
        if r is None:
            raise NotFoundError(f"call {cid} not found")
        return self._call(r)

    def resend(self, cid: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM webhook_calls WHERE id = ?", (cid,))
        if r is None:
            raise NotFoundError(f"call {cid} not found")
        h = self.hook(r["webhook_id"])
        return self._send(h, r["event"], json.loads(r["payload"]))

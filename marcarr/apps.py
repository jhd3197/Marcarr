"""Apps that use Marcarr: who they are and which analysis modules they need.

An app over HTTP (FansCut, Doblarr) registers at start with
``POST /api/v1/apps/register`` and sends the same call again now and then: each
call is an idempotent upsert and doubles as its heartbeat. It uses a key with the
``apps:register`` scope, which allows that one call and nothing else (not even
reading), so the key can live in a container's environment without opening the
library.

An app that runs inside Marcarr's process declares an entry point in the group
``marcarr.apps``; it is read when Marcarr starts::

    [project.entry-points."marcarr.apps"]
    fanscut = "fanscut.marcarr_app:MANIFEST"   # a dict, or a function returning one

An app that has not been seen for STALE_AFTER is "stale". An entry-point app is
active while it is installed.
"""

from __future__ import annotations

import builtins
import datetime as _dt
import hashlib
import ipaddress
import json
import logging
import re
import secrets
from importlib import metadata
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .common.errors import MarcarrError, NotFoundError
from .common.urlguard import check_url
from .deps import install_hint, missing_extras
from .states import STEPS

if TYPE_CHECKING:
    from .core import Core

log = logging.getLogger("marcarr.apps")

ENTRY_POINT_GROUP = "marcarr.apps"
STALE_AFTER = _dt.timedelta(days=7)
HEARTBEAT_SECONDS = 6 * 3600  # what the register reply suggests; well inside STALE_AFTER
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")
MODULES = STEPS


class AppConflict(MarcarrError):
    """The name belongs to another app (another key, or an installed entry point)."""


class AppForbidden(MarcarrError):
    """The caller may not change this app (only the person or the key that registered it)."""


AUTO = "auto"  # base_url: the address the register call came from (with `port`)


class Manifest(BaseModel):
    """What an app says about itself."""

    model_config = ConfigDict(extra="ignore")

    name: str
    version: str = Field(default="", max_length=40)
    base_url: str = Field(default="", max_length=500)
    webhook_url: str = Field(default="", max_length=500)
    needs: list[str] = Field(default_factory=list, max_length=20)
    port: int | None = Field(default=None, ge=1, le=65535)  # with base_url "auto"
    webhook_progress: bool = False  # modules.changed calls also carry the app's backfill progress

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = str(v or "").strip().lower()
        if not NAME_RE.match(v):
            raise ValueError("name: 1-40 characters, a-z 0-9 . _ - (starting with a letter or digit)")
        return v

    @field_validator("version", "base_url", "webhook_url")
    @classmethod
    def _strip(cls, v: str) -> str:
        return str(v or "").strip()

    @field_validator("needs")
    @classmethod
    def _needs(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(str(x).strip().lower() for x in v if str(x).strip()))


def _now() -> _dt.datetime:
    return _dt.datetime.now().replace(microsecond=0)


def module_status(needs: list[str]) -> dict[str, dict[str, Any]]:
    """Per asked-for module: "available", "missing_extra" (with the extras and the
    pip command) or "unknown" (not a Marcarr module)."""
    out: dict[str, dict[str, Any]] = {}
    for m in needs:
        if m not in MODULES:
            out[m] = {"status": "unknown", "detail": f"Marcarr has no module {m!r}; "
                      f"it has {', '.join(MODULES)}"}
            continue
        extras = missing_extras(m)
        if extras:
            out[m] = {"status": "missing_extra", "extras": extras, "install": install_hint(extras),
                      "detail": f"{m} needs marcarr[{','.join(extras)}], which is not installed"}
        else:
            out[m] = {"status": "available"}
    return out


class Apps:
    def __init__(self, core: Core):
        self.core = core
        self.db = core.db

    # -- reading ------------------------------------------------------------------------
    def _status(self, r: Any, now: _dt.datetime | None = None) -> str:
        if r["source"] == "entry_point":
            return r["status"]  # active while installed; stale once it is gone
        try:
            seen = _dt.datetime.fromisoformat(r["last_seen"])
        except ValueError:
            return "stale"
        return "active" if (now or _now()) - seen <= STALE_AFTER else "stale"

    def _view(self, r: Any, now: _dt.datetime | None = None) -> dict[str, Any]:
        return {"name": r["name"], "version": r["version"], "needs": json.loads(r["needs"]),
                "base_url": r["base_url"], "webhook_url": r["webhook_url"],
                "webhook_progress": bool(r["webhook_progress"]), "source": r["source"],
                "status": self._status(r, now), "first_seen": r["first_seen"],
                "last_seen": r["last_seen"]}

    def list(self) -> list[dict[str, Any]]:
        now = _now()
        rows = self.db.query("SELECT * FROM apps ORDER BY name")
        out = [self._view(r, now) for r in rows]
        for r, v in zip(rows, out, strict=True):  # keep the stored status current
            if r["status"] != v["status"]:
                self.db.execute("UPDATE apps SET status = ? WHERE name = ?", (v["status"], r["name"]))
        return out

    def get(self, name: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM apps WHERE name = ?", (str(name).lower(),))
        if r is None:
            raise NotFoundError(f"no app {name!r} has registered")
        return self._view(r)

    def active(self) -> builtins.list[dict[str, Any]]:
        return [a for a in self.list() if a["status"] == "active"]

    # -- registering --------------------------------------------------------------------
    def parse(self, body: Any, client_ip: str | None = None) -> Manifest:
        """The manifest, validated. base_url "auto" becomes http://<the caller's
        address>:<port> (the address as server.trusted_proxies resolve it); a
        webhook_url that starts with "/" is joined to base_url. Both then pass the
        outbound URL check."""
        if not isinstance(body, dict):
            raise MarcarrError("send the app's manifest as a JSON object")
        try:
            m = Manifest.model_validate(body)
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(x) for x in first.get("loc", ()))
            raise MarcarrError(f"manifest {where}: {first.get('msg', 'invalid')}") from exc
        if m.base_url.lower() == AUTO:
            m.base_url = self._auto_base(m.port, client_ip)
        if m.webhook_url.startswith("/"):
            if not m.base_url:
                raise MarcarrError("manifest webhook_url: a path needs a base_url (or \"auto\")")
            m.webhook_url = m.base_url.rstrip("/") + m.webhook_url
        allow = self.core.cfg.server.outbound_allow
        for url, what in ((m.base_url, "base_url"), (m.webhook_url, "webhook_url")):
            if url:
                check_url(url, allow=allow, what=f"app {what}")
        return m

    @staticmethod
    def _auto_base(port: int | None, client_ip: str | None) -> str:
        if port is None:
            raise MarcarrError('manifest base_url "auto" needs port (the app\'s own port)')
        host = (client_ip or "").strip()
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            if not host or not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
                raise MarcarrError('base_url "auto": the caller\'s address is unknown; '
                                   "send base_url") from None
            return f"http://{host}:{port}"
        return f"http://[{ip}]:{port}" if ip.version == 6 else f"http://{ip}:{port}"

    def modules_for(self, needs: builtins.list[str],
                    by: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
        """Per module an app needs: available or not, and whether and how it runs."""
        status = module_status(needs)
        for name, on in self.core.modules.for_app([n for n in needs if n in MODULES], by).items():
            status[name].update(on)
        return status

    def register(self, body: Any, *, source: str = "http", key_id: str | None = None,
                 admin: bool = False, client_ip: str | None = None) -> dict[str, Any]:
        """Add or refresh an app (idempotent: the same call again is a heartbeat).

        An app key may only refresh a name it registered itself, and never an app
        installed as an entry point; the admin (or Marcarr's own start) may."""
        m = self.parse(body, client_ip)
        now = _now().isoformat()
        with self.db.transaction():
            old = self.db.one("SELECT * FROM apps WHERE name = ?", (m.name,))
            was = [] if old is None or self._status(old) != "active" else json.loads(old["needs"])
            if old is not None and source == "http" and not admin:
                if old["source"] == "entry_point" and old["status"] == "active":
                    raise AppConflict(f"{m.name} is installed inside Marcarr; it cannot be "
                                      "registered over HTTP")
                if old["key_id"] and key_id and old["key_id"] != key_id:
                    raise AppConflict(f"{m.name} was registered with another key")
            known = [n for n in m.needs if n in MODULES]
            secret = (old["webhook_secret"] if old is not None else "") or (
                secrets.token_hex(16) if source == "http" else "")
            if old is None:
                self.db.execute(
                    "INSERT INTO apps (name, version, needs, base_url, webhook_url, source, key_id,"
                    " status, first_seen, last_seen, webhook_secret, webhook_progress)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (m.name, m.version, json.dumps(known), m.base_url, m.webhook_url, source,
                     key_id, "active", now, now, secret, int(m.webhook_progress)))
            else:
                self.db.execute(
                    "UPDATE apps SET version = ?, needs = ?, base_url = ?, webhook_url = ?,"
                    " source = ?, key_id = COALESCE(?, key_id), status = 'active', last_seen = ?,"
                    " webhook_secret = ?, webhook_progress = ? WHERE name = ?",
                    (m.version, json.dumps(known), m.base_url, m.webhook_url, source, key_id,
                     now, secret, int(m.webhook_progress), m.name))
        app = self.get(m.name)
        mods = self.core.modules
        # a new need: backfill it; the others hear about the change, this app reads the reply
        mods.changed(fresh=[n for n in known if n not in was], skip=m.name)
        by = {i["module"]: i for i in mods.overview()}
        self.db.execute("UPDATE apps SET modules_sent = ? WHERE name = ?",
                        (self.digest(self.modules_for(known, by)), m.name))
        reply: dict[str, Any] = {
            "app": app, "modules": self.modules_for(m.needs, by),
            "progress": mods.progress()["apps"].get(m.name),
            "heartbeat_seconds": HEARTBEAT_SECONDS,
            "stale_after_seconds": int(STALE_AFTER.total_seconds())}
        if source == "http":
            # the key that owns the name: checks the modules.changed pushes with it
            reply["webhook_secret"] = secret
        return reply

    @staticmethod
    def digest(block: dict[str, Any]) -> str:
        """A short fingerprint of an app's module block (what was last pushed)."""
        raw = json.dumps(block, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(raw).hexdigest()[:24]

    def can_change(self, name: str, *, key_id: str | None, admin: bool) -> Any:
        """The app's row when the caller may change or read it as its owner: the person
        (admin), or the app key that registered it."""
        r = self.db.one("SELECT * FROM apps WHERE name = ?", (str(name).lower(),))
        if r is None:
            raise NotFoundError(f"no app {name!r} has registered")
        if not admin and (not r["key_id"] or r["key_id"] != key_id):
            raise AppForbidden(f"only the person or the key that registered {r['name']} may "
                               "do this")
        return r

    def remove(self, name: str, *, key_id: str | None = None, admin: bool = False) -> None:
        """Delete a registration (DELETE /apps/{name}). The modules it alone turned on
        stop getting new work; what was found stays. An app installed inside Marcarr
        cannot be removed while installed: it comes back at the next start."""
        r = self.can_change(name, key_id=key_id, admin=admin)
        if r["source"] == "entry_point" and r["status"] == "active":
            raise AppConflict(f"{r['name']} is installed inside Marcarr; uninstall it instead")
        self.db.execute("DELETE FROM apps WHERE name = ?", (r["name"],))
        self.core.modules.changed()

    def forget(self, name: str) -> None:
        self.get(name)
        self.db.execute("DELETE FROM apps WHERE name = ?", (str(name).lower(),))

    # -- in-process apps ----------------------------------------------------------------
    def scan_entry_points(self) -> builtins.list[str]:
        """Register every app in the ``marcarr.apps`` entry point group; mark the ones
        that were registered that way before and are gone as stale. The names found."""
        found: builtins.list[str] = []
        try:
            eps = list(metadata.entry_points(group=ENTRY_POINT_GROUP))
        except Exception:  # noqa: BLE001 - a broken environment must not stop Marcarr
            log.exception("could not read the %s entry points", ENTRY_POINT_GROUP)
            eps = []
        for ep in eps:
            try:
                obj = ep.load()
                manifest = obj() if callable(obj) else obj
                manifest = getattr(manifest, "manifest", manifest)
                if not isinstance(manifest, dict):
                    raise MarcarrError("the entry point must give a dict (or return one)")
                manifest = {"name": ep.name, **manifest}
                self.register(manifest, source="entry_point", admin=True)
                found.append(str(manifest["name"]).lower())
            except Exception as exc:  # noqa: BLE001 - one bad app must not stop the others
                log.warning("app entry point %s could not be registered: %s", ep.name, exc)
        gone = self.db.query("SELECT name FROM apps WHERE source = 'entry_point' AND status = 'active'")
        for r in gone:
            if r["name"] not in found:
                self.db.execute("UPDATE apps SET status = 'stale' WHERE name = ?", (r["name"],))
        self.core.modules.forget()
        if found:
            log.info("apps installed in this Marcarr: %s", ", ".join(found))
        return found

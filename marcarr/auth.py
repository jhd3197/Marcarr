"""API keys for connected apps, each with scopes:

* ``read``: everything GET
* ``propose``: add tags as proposals (FansCut, Doblarr, MCP clients)
* ``review``: keep, drop and edit tags, confirm faces (the review pages)
* ``run``: queue analysis
* ``apps:register``: register the app and send its heartbeat
  (``POST /apps/register``), and nothing else: not even reading. Any other scope
  includes reading.

A request with a key is held to its scopes. Settings and key management are
never open to an app key: they are for the person at the web UI, signed in.

The **admin key** is the person's own: it opens everything, including the web
UI (``POST /auth/login`` turns it into a session cookie). It is made on the
setup screen, by ``marcarr admin-key``, or given as ``MARCARR_ADMIN_KEY``
(or ``MARCARR_ADMIN_KEY_FILE``). Until one exists Marcarr is in setup mode:
only this machine (loopback), or someone with the setup code printed in the
log, may open it. See ``routes/common.py`` for who needs what.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .common.errors import MarcarrError, NotFoundError
from .db import Database, dumps

SCOPES = ("read", "propose", "review", "run", "apps:register")
DATA_SCOPES = frozenset({"read", "propose", "review", "run"})  # each of these may also read
REGISTER = "apps:register"
ADMIN = "admin"  # stored on admin keys only; never given to an app key
ENV_ADMIN = "MARCARR_ADMIN_KEY"
SESSION_DAYS = 30


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


class Keys:
    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def _row(r: Any) -> dict[str, Any]:
        scopes = json.loads(r["scopes"])
        return {"id": r["id"], "name": r["name"], "prefix": r["prefix"],
                "scopes": scopes, "admin": ADMIN in scopes, "created_at": r["created_at"],
                "last_used": r["last_used"]}

    def list(self) -> list[dict[str, Any]]:
        return [self._row(r) for r in self.db.query("SELECT * FROM api_keys ORDER BY created_at")]

    # -- the admin key -------------------------------------------------------------------
    @staticmethod
    def env_admin_key() -> str:
        """MARCARR_ADMIN_KEY, or the contents of MARCARR_ADMIN_KEY_FILE ("" for neither)."""
        val = os.environ.get(ENV_ADMIN, "").strip()
        file = os.environ.get(f"{ENV_ADMIN}_FILE", "").strip()
        if not val and file:
            try:
                val = Path(file).read_text(encoding="utf-8").strip()
            except OSError:
                return ""
        return val

    def admin_exists(self) -> bool:
        """Is setup done: an admin key in the database or the environment?"""
        if self.env_admin_key():
            return True
        return any(ADMIN in json.loads(r["scopes"]) for r in self.db.query("SELECT scopes FROM api_keys"))

    def make_admin(self, name: str = "Admin") -> dict[str, Any]:
        """A new admin key (shown once). Any earlier admin key in the database stops
        working, and so does every web session signed with it."""
        self.db.execute("DELETE FROM api_keys WHERE scopes LIKE ?", (f'%"{ADMIN}"%',))
        key = "mk_" + secrets.token_urlsafe(32)
        kid = uuid.uuid4().hex[:10]
        self.db.execute("INSERT INTO api_keys (id, name, key_hash, prefix, scopes, created_at)"
                        " VALUES (?,?,?,?,?,?)",
                        (kid, name[:60] or "Admin", _hash(key), key[:7], dumps([ADMIN]), _now()))
        self.rotate_sessions()
        return {**self.get(kid), "key": key}

    def is_admin(self, key: str) -> bool:
        env = self.env_admin_key()
        if env and hmac.compare_digest(key.encode(), env.encode()):
            return True
        who = self.check(key, touch=True)
        return bool(who and who["admin"])

    # -- web sessions --------------------------------------------------------------------
    def _session_secret(self) -> bytes:
        r = self.db.one("SELECT value FROM kv WHERE key = 'session_secret'")
        if r is None:
            return self.rotate_sessions().encode()
        return str(json.loads(r["value"])).encode()

    def rotate_sessions(self) -> str:
        """Sign every web session out (a new signing secret); returns the new secret."""
        secret = secrets.token_hex(32)
        self.db.execute("INSERT OR REPLACE INTO kv (key, value) VALUES ('session_secret', ?)",
                        (dumps(secret),))
        return secret

    def new_session(self) -> str:
        """A session cookie value: ``s1.<expires>.<hmac>``, never the key itself."""
        exp = str(int(time.time()) + SESSION_DAYS * 86400)
        sig = hmac.new(self._session_secret(), f"s1.{exp}".encode(), hashlib.sha256).hexdigest()
        return f"s1.{exp}.{sig}"

    def check_session(self, token: str) -> bool:
        parts = (token or "").split(".")
        if len(parts) != 3 or parts[0] != "s1" or not parts[1].isdigit():
            return False
        if int(parts[1]) < time.time():
            return False
        want = hmac.new(self._session_secret(), f"s1.{parts[1]}".encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, parts[2])

    def add(self, name: str, scopes: Sequence[str]) -> dict[str, Any]:
        name = (name or "").strip()[:60]
        if not name:
            raise MarcarrError("give the app a name")
        bad = [s for s in scopes if s not in SCOPES]  # "admin" included: see make_admin
        if bad:
            raise MarcarrError(f"unknown scope: {', '.join(bad)}")
        key = "mk_" + secrets.token_urlsafe(24)
        kid = uuid.uuid4().hex[:10]
        self.db.execute("INSERT INTO api_keys (id, name, key_hash, prefix, scopes, created_at)"
                        " VALUES (?,?,?,?,?,?)",
                        (kid, name, _hash(key), key[:7], dumps(scopes or ["read"]), _now()))
        return {**self.get(kid), "key": key}

    def get(self, kid: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM api_keys WHERE id = ?", (kid,))
        if r is None:
            raise NotFoundError(f"key {kid} not found")
        return self._row(r)

    def renew(self, kid: str) -> dict[str, Any]:
        if self.get(kid)["admin"]:
            return self.make_admin(self.get(kid)["name"])
        key = "mk_" + secrets.token_urlsafe(24)
        self.db.execute("UPDATE api_keys SET key_hash = ?, prefix = ? WHERE id = ?",
                        (_hash(key), key[:7], kid))
        return {**self.get(kid), "key": key}

    def delete(self, kid: str) -> None:
        admin = self.get(kid)["admin"]
        self.db.execute("DELETE FROM api_keys WHERE id = ?", (kid,))
        if admin:
            self.rotate_sessions()

    def check(self, key: str, *, touch: bool = True) -> dict[str, Any] | None:
        """The key's row, or None. Rows are found by their prefix and the hashes compared
        in constant time."""
        if not key or not key.startswith("mk_"):
            return None
        want = _hash(key)
        found = None
        for r in self.db.query("SELECT * FROM api_keys WHERE prefix = ?", (key[:7],)):
            if hmac.compare_digest(str(r["key_hash"]), want):
                found = r
        if found is None:
            return None
        if touch:
            self.db.execute("UPDATE api_keys SET last_used = ? WHERE id = ?", (_now(), found["id"]))
        return self._row(found)

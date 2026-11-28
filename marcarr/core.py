"""The running service: config, database, job queue, Plex. The API routes, the
CLI and the MCP server all go through one Core."""

from __future__ import annotations

import dataclasses
import logging
import secrets
import threading
from pathlib import Path
from typing import Any

import requests

from . import config as cfgmod
from . import proc
from .auth import Keys
from .common.clients.plex import PlexClient
from .common.net import apply_proxy
from .common.redact import set_secrets
from .common.security import set_trusted_proxies
from .common.urlguard import UnsafeURL, check_url
from .config import Config
from .db import Database
from .jobs import JobStore, Worker
from .stages import vocab
from .states import Caps, caps
from .store import Store

log = logging.getLogger("marcarr")


class Core:
    def __init__(self, cfg: Config, cfg_path: Path | str | None = None, *, start_worker: bool = True):
        self.cfg = cfg
        set_secrets([*cfg.secret_values(), Keys.env_admin_key()])
        set_trusted_proxies(cfg.server.trusted_proxies)
        # Lets another machine finish setup while there is no admin key; printed in the
        # log at start, new on every start.
        self.setup_code = "-".join(secrets.token_hex(2).upper() for _ in range(3))
        self.cfg_path = Path(cfg_path) if cfg_path else cfgmod.default_path()
        proc.install()  # low OS priority for ffmpeg during a backfill
        self.cfg.data_dir.mkdir(parents=True, exist_ok=True)
        self.db = Database(cfg.db_path)
        self.store = Store(self.db)
        vocab.use_custom(self.store.custom_tags)  # tag lookups see "My tags" too
        self.jobs = JobStore(self.db)
        self.keys = Keys(self.db)
        self.session = requests.Session()  # internet calls: catalogues, cast photos
        self.session.headers["User-Agent"] = "Marcarr"
        apply_proxy(self.session, cfg.network)
        self._lock = threading.Lock()
        self._plex: PlexClient | None = None
        self._plex_key: tuple[str, str] | None = None
        self._caps: Caps | None = None

        from . import apps, cuts, events, library, modules, pipeline, research

        self.events = events.Events(self)
        self.apps = apps.Apps(self)
        self.modules = modules.Modules(self)
        self.pipeline = pipeline.Pipeline(self)
        self.library = library.Library(self)
        self.cuts = cuts.Cuts(self)
        self.research = research.Research(self)
        handlers = {
            "analyse": self.pipeline.job_analyse,
            "scan": self.library.job_scan,
            "labels": self.library.job_labels,
            "face_models": self.pipeline.job_face_models,
            "compare": self.cuts.job_compare,
            "research": self.research.job_research,
            "backfill": self.modules.job_backfill,
        }
        self.worker = Worker(
            self.jobs,
            handlers,
            on_finish=self._finished,
            heavy_threads=int(cfg.analysis.at_once),
            backfill_threads=int(cfg.apps.backfill_at_once),
            can_start=self.modules.backfill_open,
        )
        self._move_ai_key()
        try:
            self.apps.scan_entry_points()  # apps installed in this Python (marcarr.apps)
        except Exception:  # noqa: BLE001 - never stops Marcarr from starting
            log.exception("could not read the installed apps")
        try:
            self.modules.sync()  # a backfill an app asked for, or one waiting for budget
        except Exception:  # noqa: BLE001
            log.exception("could not check what the apps need")
        if self.store.kv("paused", False):
            self.worker.pause()
        if start_worker:
            self.worker.start()

    # -- config ------------------------------------------------------------------------
    def _move_ai_key(self) -> None:
        """The single AI key of the first settings goes under its model's provider."""
        ai_cfg = self.cfg.ai
        prov = ai_cfg.model.split("/", 1)[0] if "/" in ai_cfg.model else ""
        if ai_cfg.api_key and prov and prov not in (ai_cfg.keys or {}):
            new = self.cfg.model_copy(deep=True)
            new.ai.keys = {**(ai_cfg.keys or {}), prov: ai_cfg.api_key}
            new.ai.api_key = ""
            try:
                self.save_config(new)
            except Exception:  # noqa: BLE001 - a read-only config keeps working as before
                log.warning("could not move the AI key under %s", prov)

    def save_config(self, new: Config) -> None:
        with self._lock:
            cfgmod.save(new, self.cfg_path)
            self.cfg = new
            set_secrets([*new.secret_values(), Keys.env_admin_key()])
            set_trusted_proxies(new.server.trusted_proxies)
            apply_proxy(self.session, new.network)
            self._caps = None
            self._plex = None
        if hasattr(self, "worker"):
            self.worker.set_heavy(int(new.analysis.at_once))
            self.worker.set_threads("backfill", int(new.apps.backfill_at_once))
            self.worker.wake("backfill")  # a window change may open the lane
        if hasattr(self, "modules"):
            try:
                self.modules.changed()  # a module turned on or off, a new limit...
            except Exception:  # noqa: BLE001 - the settings are saved either way
                log.exception("could not check what the apps need")

    # -- signing in ----------------------------------------------------------------------
    def log_auth(self, what: str) -> None:
        log.warning("security: %s", what)

    def auth_notice(self, host: str, port: int) -> list[str]:
        """What to tell the person at start when there is no admin key yet (else [])."""
        if self.keys.admin_exists():
            return []
        lines = [
            "Marcarr has no admin key yet, so only this machine can open it until setup is done.",
            f"  * On this machine: open http://localhost:{port} and make the admin key there.",
            f"  * From another machine: open Marcarr and enter this setup code: {self.setup_code}",
            "  * Or set MARCARR_ADMIN_KEY (or MARCARR_ADMIN_KEY_FILE) and restart,",
            "  * or run `marcarr admin-key` (Docker: docker exec -it <container> marcarr admin-key).",
        ]
        if host not in ("127.0.0.1", "localhost", "::1"):
            lines.insert(
                1, "  Since 0.2.0 other machines need the admin key (or an app key): see SECURITY.md."
            )
        return lines

    def caps(self) -> Caps:
        if self._caps is None:
            self._caps = caps(self.cfg)
        granted = self.modules.granted()
        if granted != self._caps.granted:
            self._caps = dataclasses.replace(self._caps, granted=granted)
        return self._caps

    def forget_caps(self) -> None:
        self._caps = None

    @property
    def data_dir(self) -> Path:
        return self.cfg.data_dir

    # -- Plex --------------------------------------------------------------------------
    def plex(self) -> PlexClient | None:
        url, token = self.cfg.plex.url.strip(), self.cfg.plex.token.strip()
        if not url or not token:
            return None
        try:
            check_url(url, allow=self.cfg.server.outbound_allow, what="Plex address")
        except UnsafeURL as exc:
            log.warning("not calling Plex: %s", exc)
            return None
        if self._plex is None or self._plex_key != (url, token):
            self._plex = PlexClient(url, token, timeout=self.cfg.plex.timeout, network=self.cfg.network)
            self._plex_key = (url, token)
        return self._plex

    def plex_state(self) -> str:
        """connected | not set | failing (cached for a minute)."""
        import time

        plex = self.plex()
        if plex is None:
            return "not set"
        cached = getattr(self, "_plex_state", None)
        if cached and time.time() - cached[1] < 60 and cached[2] == self._plex_key:
            return cached[0]
        try:
            plex.identity()
            state = "connected"
        except Exception:  # noqa: BLE001 - any failure is "failing"
            state = "failing"
        self._plex_state = (state, time.time(), self._plex_key)
        return state

    def map_path(self, path: str) -> str:
        """Plex's path for a file -> the path Marcarr opens."""
        for m in self.cfg.plex.path_map:
            src = m.from_.rstrip("/\\")
            if src and (path == src or path.startswith(src + "/") or path.startswith(src + "\\")):
                return m.to.rstrip("/\\") + path[len(src) :]
        return path

    # -- jobs --------------------------------------------------------------------------
    def _finished(self, job: dict[str, Any]) -> None:
        if job["kind"] == "analyse":
            self.pipeline.finished(job)

    def close(self) -> None:
        self.worker.stop()
        if vocab._custom_source == self.store.custom_tags:
            vocab.use_custom(None)
        self.db.close()

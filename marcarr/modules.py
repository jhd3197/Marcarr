"""Which analysis modules run: Settings, plus what registered apps need (docs/APPS.md).

* A module runs when Settings has it on, or when an **active** app needs it.
* ``analysis.steps.<module>: false`` turns it off for everyone: no app can turn it on.
* Free modules (local work) turn on as soon as an app needs them.
* Modules that cost AI money (COSTLY: tags) turn on for an app only once the person
  allows it in Settings (``apps.approved``), or for every app with
  ``apps.auto_approve_costly``. AI still needs a model.
* An app needing a module it did not need before (a new app, a new need, or one back
  from stale) queues a **backfill**: the current videos that lack the module are
  queued for analysis. No restart.
* Backfills keep to the AI monthly limit: tags are left out while the month's
  spend is at the limit (the backfill is "paused") and come back on the next sync
  (a heartbeat, a settings change, or a restart) once there is room again.
* An app that goes stale stops new work (its needs no longer turn modules on);
  what was found stays.
* Backfill analyses run on their own lane (``apps.backfill_at_once``, default 1),
  never in front of a film the person queued. Optional low OS priority for ffmpeg,
  optional quiet hours, and a pause toggle: see ``backfill_status``.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Any

from . import states as stmod
from .common.errors import MarcarrError, NotFoundError
from .states import STEPS

if TYPE_CHECKING:
    from .core import Core
    from .jobs import JobContext

log = logging.getLogger("marcarr.modules")

COSTLY = frozenset({"tags"})  # modules that spend AI money
BACKFILLED = "apps.backfilled"  # kv: modules apps had turned on at the last sync
PAUSED = "apps.backfill_paused"  # kv: modules whose backfill waits for AI budget
STOPPED = "apps.backfill_stopped"  # kv: the person paused catch-up
CACHE_SECONDS = 60.0


class Modules:
    def __init__(self, core: Core):
        self.core = core
        self._lock = threading.Lock()
        self._granted: tuple[float, frozenset[str]] | None = None

    # -- what is on ----------------------------------------------------------------------
    def requested(self) -> dict[str, list[str]]:
        """module -> the active apps that need it."""
        out: dict[str, list[str]] = {}
        for a in self.core.apps.active():
            for m in a["needs"]:
                if m in STEPS:
                    out.setdefault(m, []).append(a["name"])
        return out

    def forced_off(self, module: str) -> bool:
        return not self.core.cfg.analysis.steps.get(module, True)

    def user_on(self, module: str) -> bool:
        cfg = self.core.cfg
        if self.forced_off(module):
            return False
        if module == "faces":
            return cfg.faces.enabled
        if module == "tags":
            return cfg.ai.enabled
        return True

    def approved(self, module: str, app: str) -> bool:
        a = self.core.cfg.apps
        return module not in COSTLY or a.auto_approve_costly or app in a.approved.get(module, [])

    def _compute(self) -> frozenset[str]:
        return frozenset(
            m
            for m, apps in self.requested().items()
            if not self.forced_off(m) and any(self.approved(m, a) for a in apps)
        )

    def granted(self) -> frozenset[str]:
        """Modules that run because an active, allowed app needs them (cached a minute:
        an app turning stale is noticed within CACHE_SECONDS)."""
        with self._lock:
            hit = self._granted
            if hit is not None and time.monotonic() - hit[0] < CACHE_SECONDS:
                return hit[1]
        g = self._compute()
        with self._lock:
            self._granted = (time.monotonic(), g)
        return g

    def forget(self) -> None:
        with self._lock:
            self._granted = None

    def budget_ok(self) -> bool:
        limit = self.core.cfg.ai.monthly_limit
        return not limit or self.core.store.month_cost() < limit

    # -- catch-up throttle ----------------------------------------------------------------
    def backfill_open(self, lane: str | None = None) -> bool:
        """The backfill lane may start a job: not paused, and inside the quiet-hours
        window (empty window: any time). Other lanes are always open (the global
        Activity pause is handled by the worker)."""
        if lane is not None and lane != "backfill":
            return True
        if self.core.store.kv(STOPPED, False):
            return False
        from .config import in_daily_window

        cfg = self.core.cfg.apps
        return in_daily_window(cfg.backfill_window_start, cfg.backfill_window_end)

    def backfill_status(self) -> dict[str, Any]:
        cfg = self.core.cfg.apps

        def _n(status: str) -> int:
            row = self.core.db.one(
                "SELECT COUNT(*) AS n FROM jobs WHERE lane = ? AND status = ?", ("backfill", status)
            )
            return int(row["n"]) if row else 0

        queued, running = _n("queued"), _n("running")
        from .config import in_daily_window

        paused = bool(self.core.store.kv(STOPPED, False))
        in_window = in_daily_window(cfg.backfill_window_start, cfg.backfill_window_end)
        return {
            "paused": paused,
            "in_window": in_window,
            "open": (not paused) and in_window,
            "at_once": cfg.backfill_at_once,
            "low_priority": cfg.backfill_low_priority,
            "window_start": cfg.backfill_window_start,
            "window_end": cfg.backfill_window_end,
            "queued": queued,
            "running": running,
        }

    def set_paused(self, paused: bool) -> dict[str, Any]:
        self.core.store.set_kv(STOPPED, bool(paused))
        worker = getattr(self.core, "worker", None)
        if worker is not None:
            worker.wake("backfill")
        return self.backfill_status()

    def overview(self) -> list[dict[str, Any]]:
        """One entry per module, for Settings and GET /modules."""
        req = self.requested()
        granted = self._compute()
        caps = self.core.caps()
        paused = set(self.core.store.kv(PAUSED, []) or [])
        out = []
        for m in STEPS:
            apps = req.get(m, [])
            waiting = [a for a in apps if not self.approved(m, a)]
            info: dict[str, Any] = {
                "module": m,
                "costly": m in COSTLY,
                "settings": self.user_on(m),
                "requested_by": apps,
                "waiting_for_approval": waiting,
                "approved_for": list(self.core.cfg.apps.approved.get(m, [])),
                "on": False,
                "state": "off",
                "detail": "",
                "backfill": "paused" if m in paused else "",
            }
            if self.forced_off(m):
                info["state"], info["detail"] = "forced_off", "Turned off in Settings"
            elif self.user_on(m) or m in granted:
                info["on"], info["state"] = True, "on"
                info["detail"] = (
                    "On in Settings"
                    if self.user_on(m)
                    else "On for " + ", ".join(a for a in apps if self.approved(m, a))
                )
                no = stmod.unsupported(m, self.core.cfg, _with(caps, granted))
                if no:
                    info["state"], info["detail"] = "unavailable", no[1]
            elif waiting:
                info["state"] = "needs_approval"
                info["detail"] = (
                    "Requested by " + ", ".join(waiting) + ". It costs AI money: allow it in Settings."
                )
            if m == "tags" and info["backfill"] == "paused":
                info["detail"] += (
                    " " if info["detail"] else ""
                ) + "Backfill paused: this month's AI limit is reached."
            out.append(info)
        return out

    def for_app(self, needs: list[str]) -> dict[str, dict[str, Any]]:
        """The enablement part of a register reply, per module the app needs."""
        by = {i["module"]: i for i in self.overview()}
        return {
            m: {
                "enabled": by[m]["on"] and by[m]["state"] == "on",
                "state": by[m]["state"],
                "detail": by[m]["detail"],
            }
            for m in needs
            if m in by
        }

    # -- the person's choices --------------------------------------------------------------
    def approve(self, module: str, app: str, allow: bool = True) -> dict[str, Any]:
        """Allow (or stop allowing) a costly module for one app."""
        if module not in STEPS:
            raise NotFoundError(f"no module {module!r}")
        if module not in COSTLY:
            raise MarcarrError(f"{module} costs nothing: it turns on without asking")
        app = str(app or "").strip().lower()
        if allow:
            self.core.apps.get(app)  # only an app that registered
        cfg = self.core.cfg
        names = set(cfg.apps.approved.get(module, []))
        names = names | {app} if allow else names - {app}
        approved = {**cfg.apps.approved, module: sorted(names)}
        new = cfg.model_copy(deep=True)
        new.apps = type(cfg.apps).model_validate({**cfg.apps.model_dump(), "approved": approved})
        self.core.save_config(new)  # -> changed()
        return next(i for i in self.overview() if i["module"] == module)

    # -- backfills -----------------------------------------------------------------------
    def changed(self, fresh: list[str] | tuple[str, ...] = ()) -> list[str]:
        """Something that decides what is on changed: forget the cache and sync."""
        self.forget()
        return self.sync(fresh)

    def sync(self, fresh: list[str] | tuple[str, ...] = ()) -> list[str]:
        """Queue a backfill of every module apps now turn on that they did not at the
        last sync, plus `fresh` (modules an app needs anew), plus a paused backfill
        once there is AI budget again. Returns the modules queued."""
        worker = getattr(self.core, "worker", None)
        if worker is None:
            return []
        store = self.core.store
        granted = self._compute()
        with self._lock:
            self._granted = (time.monotonic(), granted)
        before = set(store.kv(BACKFILLED, []) or [])
        paused = set(store.kv(PAUSED, []) or [])
        resume = {m for m in paused if m in granted} if self.budget_ok() else set()
        todo = [m for m in STEPS if m in granted and (m not in before or m in fresh or m in resume)]
        if sorted(before) != sorted(granted):
            store.set_kv(BACKFILLED, sorted(granted))
        if paused - granted:
            store.set_kv(PAUSED, sorted(paused & granted))
        if todo:
            worker.submit("backfill", "Analyse the library for " + ", ".join(todo), {"modules": todo})
            log.info("apps need %s: backfill queued", ", ".join(todo))
        return todo

    def budget_hit(self) -> None:
        """The tags step met the monthly limit: an app's tags backfill waits."""
        if "tags" in self.granted():
            paused = set(self.core.store.kv(PAUSED, []) or [])
            if "tags" not in paused:
                self.core.store.set_kv(PAUSED, sorted(paused | {"tags"}))

    def job_backfill(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        """Queue every current video that lacks one of the modules (and what they read)."""
        core, store = self.core, self.core.store
        self.forget()
        on = self.granted()
        mods = [
            m for m in STEPS if m in (payload.get("modules") or []) and (m in on or self.user_on(m))
        ]  # an app that went stale: no new work
        exclude: set[str] = set()
        paused = set(store.kv(PAUSED, []) or [])
        costly = [m for m in mods if m in COSTLY]
        if costly and not self.budget_ok():
            exclude |= set(costly)
            mods = [m for m in mods if m not in COSTLY]
            store.set_kv(PAUSED, sorted(paused | set(costly)))
        elif costly and paused & set(costly):
            store.set_kv(PAUSED, sorted(paused - set(costly)))
        if not self.budget_ok():
            exclude |= COSTLY  # never add tags as a dependent while at the limit
        caps = core.caps()
        rows = store.all_step_rows()
        videos = store.current_videos()
        n = 0
        for i, v in enumerate(videos):
            ctx.check()
            if i % 50 == 0:
                ctx.progress(i / max(1, len(videos)), f"{i} of {len(videos)} videos")
            info = stmod.step_info(rows.get(v["id"], {}), core.cfg, caps)
            want: set[str] = set()

            def add(s: str, info: dict[str, dict[str, Any]] = info, want: set[str] = want) -> None:
                if s in want or s in exclude or not stmod.needs_run(info[s]["state"]):
                    return
                want.add(s)
                for d in stmod.DEPS[s]:
                    add(d)

            for m in mods:
                add(m)
            if (
                want
                and core.pipeline.submit(
                    v["id"], [s for s in STEPS if s in want], exclude=exclude, backfill=True
                )["queued"]
            ):
                n += 1
        msg = f"{n} videos queued for {', '.join(mods) or 'nothing'}"
        if exclude & set(costly):
            msg += "; tags wait for AI budget (monthly limit reached)"
        return {"queued": n, "modules": mods, "paused": sorted(exclude & set(costly)), "message": msg}


def _with(caps: stmod.Caps, granted: frozenset[str]) -> stmod.Caps:
    import dataclasses

    return dataclasses.replace(caps, granted=granted)

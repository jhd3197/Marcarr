"""Apps that use Marcarr: registration (and heartbeat), the list Settings shows, and
the modules they turn on (with the person's say on the ones that cost money)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from ..apps import AppConflict, AppForbidden
from ..auth import DATA_SCOPES, REGISTER
from ..common.security import client_ip, rate_limit
from .common import READ, REGISTER_APP, UI, core, scope

router = APIRouter()

REGISTER_LIMIT = Depends(rate_limit("apps_register", 30, 60))


@router.post("/apps/register", dependencies=[REGISTER_LIMIT])
def register(request: Request, body: Any = Body(...), who: Any = REGISTER_APP) -> dict[str, Any]:  # noqa: B008
    """Add or refresh an app; the same call again is its heartbeat. The reply says,
    per module the app needs, whether this Marcarr can run it."""
    try:
        return core().apps.register(body, key_id=who["id"] if who else None, admin=who is None,
                                    client_ip=client_ip(request))
    except AppConflict as exc:
        raise HTTPException(409, str(exc)) from exc


def _register_or_read(request: Request) -> dict[str, Any] | None:
    """The caller of an app's own routes: a key with apps:register (checked against the
    app below), a key that may read, or the person (None)."""
    try:
        return scope(REGISTER)(request)
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
    return scope("read")(request)


APP_CALLER = Depends(_register_or_read)


@router.get("/apps", dependencies=[READ])
def apps() -> list[dict[str, Any]]:
    return core().apps.list()


@router.get("/apps/{name}", dependencies=[READ])
def app(name: str) -> dict[str, Any]:
    return core().apps.get(name)


@router.get("/apps/{name}/modules")
def app_modules(name: str, who: Any = APP_CALLER) -> dict[str, Any]:  # noqa: B008
    """What the register reply says about an app's modules, without registering: for
    the app's own apps:register key, any key that may read, or the person."""
    c = core()
    may_read = who is None or bool(DATA_SCOPES & set(who["scopes"]))
    if not may_read:
        try:
            c.apps.can_change(name, key_id=who["id"], admin=False)
        except AppForbidden as exc:
            raise HTTPException(403, str(exc)) from exc
    a = c.apps.get(name)
    return {"app": a, "modules": c.apps.modules_for(a["needs"]),
            "progress": c.modules.progress()["apps"].get(a["name"])}


@router.delete("/apps/{name}")
def remove_app(name: str, who: Any = REGISTER_APP) -> dict[str, Any]:  # noqa: B008
    """Forget an app: the person (admin key or a signed-in browser), or the app's own
    apps:register key for itself. Another key gets 403; an app installed inside
    Marcarr gets 409 (it comes back at the next start)."""
    try:
        core().apps.remove(name, key_id=who["id"] if who else None, admin=who is None)
    except AppForbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except AppConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"removed": name.lower()}


@router.get("/modules", dependencies=[READ])
def modules() -> list[dict[str, Any]]:
    """Per module: on or off, and why (Settings, which apps need it, waiting for the
    person to allow a costly one)."""
    return core().modules.overview()


@router.post("/modules/{module}/approve", dependencies=[UI])
def approve(module: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:  # noqa: B008
    """Let one app turn on a module that costs AI money. The person only (admin key or
    a signed-in browser): an app cannot approve its own spending."""
    return core().modules.approve(module, str(body.get("app") or ""), True)


@router.post("/modules/{module}/revoke", dependencies=[UI])
def revoke(module: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:  # noqa: B008
    return core().modules.approve(module, str(body.get("app") or ""), False)


@router.get("/backfill", dependencies=[READ])
def backfill() -> dict[str, Any]:
    """Catch-up for modules an app turned on: whether it is running, paused, or
    waiting for its quiet hours, and how many of its jobs are queued."""
    return core().modules.backfill_status()


@router.post("/backfill/pause", dependencies=[UI])
def pause_backfill() -> dict[str, Any]:
    """Stop starting new catch-up analyses. Jobs already running finish. A film
    the person queued is not affected."""
    return core().modules.set_paused(True)


@router.post("/backfill/resume", dependencies=[UI])
def resume_backfill() -> dict[str, Any]:
    return core().modules.set_paused(False)


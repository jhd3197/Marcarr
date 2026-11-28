"""Apps that use Marcarr: registration (and heartbeat), the list Settings shows, and
the modules they turn on (with the person's say on the ones that cost money)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from ..apps import AppConflict
from ..common.security import rate_limit
from .common import READ, REGISTER_APP, UI, core

router = APIRouter()

REGISTER_LIMIT = Depends(rate_limit("apps_register", 30, 60))


@router.post("/apps/register", dependencies=[REGISTER_LIMIT])
def register(request: Request, body: Any = Body(...), who: Any = REGISTER_APP) -> dict[str, Any]:  # noqa: B008
    """Add or refresh an app; the same call again is its heartbeat. The reply says,
    per module the app needs, whether this Marcarr can run it."""
    try:
        return core().apps.register(body, key_id=who["id"] if who else None, admin=who is None)
    except AppConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/apps", dependencies=[READ])
def apps() -> list[dict[str, Any]]:
    return core().apps.list()


@router.get("/apps/{name}", dependencies=[READ])
def app(name: str) -> dict[str, Any]:
    return core().apps.get(name)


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


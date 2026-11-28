"""Apps that use Marcarr: registration (and heartbeat), and the list Settings shows."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from ..apps import AppConflict
from ..common.security import rate_limit
from .common import READ, REGISTER_APP, core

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

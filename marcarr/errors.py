"""Exception hierarchy: kept here for old imports; it lives in marcarr.common.errors."""

from __future__ import annotations

from .common.errors import (  # noqa: F401
    AppError,
    AuthError,
    ClientConnectError,
    ClientError,
    ClientNotFoundError,
    ClientTimeoutError,
    ConfigError,
    FFmpegError,
    ForbiddenError,
    JobCancelled,
    MarcarrError,
    NotFoundError,
    RateLimitedError,
    RemoteNotFoundError,
    ServerError,
    error_for_status,
)

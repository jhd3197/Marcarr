"""Exception hierarchy: kept here for old imports; it lives in marcarr.common.errors."""

from __future__ import annotations

from .common.errors import (  # noqa: F401
    AppError,
    ClientError,
    ConfigError,
    FFmpegError,
    JobCancelled,
    MarcarrError,
    NotFoundError,
)

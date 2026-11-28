"""Exception hierarchy; servers map these onto HTTP statuses (400, 404, 502...)."""

from __future__ import annotations


class MarcarrError(Exception):
    """Base for every error raised on purpose. Apps may subclass it for their own."""


AppError = MarcarrError  # a neutral name for apps that are not Marcarr


class ConfigError(MarcarrError):
    """A config file or a settings change is invalid."""


class NotFoundError(MarcarrError):
    pass


class ClientError(MarcarrError):
    """A remote service (Sonarr, Plex, a catalogue) failed or refused."""

    def __init__(self, message: str, status: int | None = None, retry_after: str | None = None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


class FFmpegError(MarcarrError):
    pass


class JobCancelled(MarcarrError):
    pass

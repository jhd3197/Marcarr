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


class AuthError(ClientError):
    """HTTP 401: the service rejected the key or token. Ask for a new one."""


class ForbiddenError(ClientError):
    """HTTP 403: the credentials were accepted but may not do this (a missing scope or
    permission). Not a bad key: do not ask for new credentials because of it."""


class RemoteNotFoundError(ClientError):
    """HTTP 404 from the remote service. Not NotFoundError, which means a local object is
    missing (servers answer it with their own 404)."""


ClientNotFoundError = RemoteNotFoundError


class RateLimitedError(ClientError):
    """HTTP 429: too many calls; ``retry_after`` says when to try again, if the server did."""


class ServerError(ClientError):
    """HTTP 5xx: the service failed on its side."""


class ClientConnectError(ClientError):
    """The service could not be reached (refused, DNS, TLS). ``status`` is None."""


class ClientTimeoutError(ClientError):
    """The service did not answer within the timeout. ``status`` is None."""


def error_for_status(message: str, status: int, retry_after: str | None = None) -> ClientError:
    """The ClientError subclass for an HTTP status (ClientError itself for other 4xx)."""
    cls: type[ClientError] = ClientError
    if status == 401:
        cls = AuthError
    elif status == 403:
        cls = ForbiddenError
    elif status == 404:
        cls = RemoteNotFoundError
    elif status == 429:
        cls = RateLimitedError
    elif status >= 500:
        cls = ServerError
    return cls(message, status, retry_after)


class FFmpegError(MarcarrError):
    pass


class JobCancelled(MarcarrError):
    pass

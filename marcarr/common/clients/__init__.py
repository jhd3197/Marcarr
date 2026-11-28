"""HTTP clients: BaseClient (retries, capped image reads), PlexClient, ArrClient and
the Sonarr/Radarr clients on it, plus the proxy helpers (marcarr.common.net)."""

from ..net import NetworkCfg, apply_proxy, is_local, proxies_for
from .base import ArrClient, BaseClient, read_capped
from .plex import PlexClient
from .radarr import RadarrClient
from .sonarr import SonarrClient

__all__ = ["ArrClient", "BaseClient", "NetworkCfg", "PlexClient", "RadarrClient", "SonarrClient",
           "apply_proxy", "is_local", "proxies_for", "read_capped"]

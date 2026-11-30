"""config.yaml: schema, loading, saving, and the settings API's view of it.

Everything has a default, so a missing file still boots. Secrets (Plex token,
AI key, TMDB key) may come from the environment instead (ENV_FIELDS); the
settings API masks them and keeps the stored value when the mask comes back.
The Settings page edits this file through GET/PUT /api/v1/settings.
"""

from __future__ import annotations

import datetime as _dt
import os
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from .common.config import (  # noqa: F401 - re-exported
    MASK,
    Caller,
    ConfigBase,
    Secret,
    same_server,  # noqa: F401 - re-exported
    url_origin,  # noqa: F401 - re-exported
    url_server,  # noqa: F401 - re-exported
)
from .common.config import dig as _dig  # noqa: F401 - old name
from .common.config import read_yaml as _read_raw  # noqa: F401 - old name
from .common.errors import ConfigError  # noqa: F401 - re-exported
from .common.net import NetworkCfg

ENV_FIELDS = {
    "MARCARR_PLEX_URL": "plex.url",
    "MARCARR_PLEX_TOKEN": "plex.token",
    "MARCARR_AI_API_KEY": "ai.api_key",
    "MARCARR_TMDB_API_KEY": "catalogues.tmdb_api_key",
    "MARCARR_DATA_DIR": "server.data_dir",
    "MARCARR_PROXY": "network.proxy",
}


def parse_clock(value: str) -> _dt.time:
    """A Settings time, `HH:MM` or `HH:MM:SS`."""
    text = str(value or "").strip()
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return _dt.datetime.strptime(text, fmt).time()
        except ValueError:
            continue
    raise ValueError(f"time {value!r} is not HH:MM")


def in_daily_window(start: str, end: str, now: _dt.datetime | None = None) -> bool:
    """True when `now` is in [start, end), wrapping past midnight. Either end empty: always."""
    if not (str(start or "").strip() and str(end or "").strip()):
        return True
    t = (now or _dt.datetime.now()).time()
    a, b = parse_clock(start), parse_clock(end)
    if a == b:
        return True
    if a < b:
        return a <= t < b
    return t >= a or t < b


STEPS = ("shots", "subtitles", "scenes", "signals", "cast", "faces", "tags")
FAMILIES = (
    "occasion",
    "weather",
    "time",
    "place",
    "action",
    "beat",
    "people",
    "mood",
    "creature",
    "element",
    "content",
)


class PathMap(BaseModel):
    # Plex sees /data/movies, Marcarr sees /mnt/movies: from -> to
    from_: str = Field(default="", alias="from")
    to: str = ""

    model_config = {"populate_by_name": True}


class ServerCfg(BaseModel):
    host: str = "127.0.0.1"
    port: int = 7470
    data_dir: str = "data"
    # Before 0.2.0: whether calls from other machines needed a key. Now they always do
    # (an app key, the admin key or a web session); kept so old files still load.
    require_key: bool = False
    # Calls from this machine itself (loopback, not through a proxy) need no key once
    # setup is done. False: they sign in like everyone else. Only config.yaml changes this.
    trust_localhost: bool = True
    # Reverse proxies (IPs or CIDRs) whose X-Forwarded-For names the real caller. Also
    # MARCARR_TRUSTED_PROXIES. Only config.yaml changes this.
    trusted_proxies: list[str] = Field(default_factory=list)
    public_url: str = ""  # how other apps reach Marcarr, for links in webhooks
    # Host names served besides loopback, private IPs and LAN names (see security.py):
    # the domain of a reverse proxy, a public IP. "*" serves any Host. Also
    # MARCARR_ALLOWED_HOSTS (comma-separated). Only config.yaml changes this.
    allowed_hosts: list[str] = Field(default_factory=list)
    # Outgoing calls (webhooks, Plex, the AI endpoint, photos) never go to link-local
    # or cloud metadata addresses; host names, IPs or CIDRs listed here are exempt.
    # Also MARCARR_OUTBOUND_ALLOW. Only config.yaml changes this.
    outbound_allow: list[str] = Field(default_factory=list)


class PlexCfg(BaseModel):
    url: str = ""
    token: str = Secret()
    libraries: list[str] = Field(default_factory=list)  # section keys Marcarr looks at
    path_map: list[PathMap] = Field(default_factory=list)
    timeout: float = 15.0


class LabelsCfg(BaseModel):
    write: bool = False  # write marcarr:<tag> labels to Plex
    prefix: str = "marcarr:"
    tags: list[str] = Field(default_factory=lambda: ["christmas", "halloween", "snow", "rain"])


class AICfg(BaseModel):
    enabled: bool = False
    model: str = ""  # text model, a Prompture model string
    vision_model: str = ""  # looks at contact sheets; empty = model
    base_url: str = ""
    api_key: str = Secret()  # used when keys has none for the model's provider
    # One key per Prompture provider ("openai", "claude", "google"...), so the text and
    # the vision model may come from different providers. Masked like any secret.
    keys: dict[str, str] = Field(default_factory=dict)
    # How hard a reasoning model thinks (gpt-5, o-series, Claude with thinking).
    # Tagging reads dialogue and looks at frames: low is enough and much cheaper.
    effort: Literal["low", "medium", "high"] = "low"
    timeout: int = 120
    monthly_limit: float = 10.0  # dollars; the tags step stops when this month passes it
    auto_accept: float = Field(default=1.0, ge=0, le=1)  # AI tags this sure are kept at once


class ResearchCfg(BaseModel):
    # Look a film's cuts up online (what an Extended adds): sends the film's name and
    # year to web search and to the AI model. Off until switched on.
    enabled: bool = False
    depth: Literal["quick", "standard", "deep"] = "quick"
    max_cost: float = Field(default=0.25, ge=0.01, le=5.0)  # dollars per run


class TagsCfg(BaseModel):
    families_off: list[str] = Field(default_factory=list)
    # Tags to search for closely on every film. Empty: the occasions a film's TMDB
    # keywords name, or its subtitles say aloud, are searched for anyway.
    search_closely: list[str] = Field(default_factory=list)
    # An occasion tag (Christmas, Halloween...) less sure than this is kept only when
    # one of its see cues was seen and one of its hear cues said around it. 0 = off.
    occasion_floor: float = Field(default=0.7, ge=0, le=1)

    @field_validator("families_off")
    @classmethod
    def _families(cls, v: list[str]) -> list[str]:
        bad = [f for f in v if f not in FAMILIES]
        if bad:
            raise ValueError(f"unknown tag family: {', '.join(bad)}")
        return list(dict.fromkeys(v))


class FacesCfg(BaseModel):
    enabled: bool = True
    sure: float = 0.45  # SFace cosine score that counts as the person without asking
    maybe: float = 0.30  # below this a face stays unknown
    per_scene: int = 3  # frames looked at per scene


class GeneralCfg(BaseModel):
    theme: Literal["dark", "light", "system"] = "dark"
    language: Literal["en", "es"] = "en"
    clock: Literal["24h", "12h"] = "24h"


class AnalysisCfg(BaseModel):
    steps: dict[str, bool] = Field(default_factory=lambda: dict.fromkeys(STEPS, True))
    at_once: Literal[1, 2, 4] = 1  # videos analysed at the same time
    window_start: str = ""  # "01:00": only start work between these times ("" = any time)
    window_end: str = ""
    on_new: bool = True  # analyse what Plex adds
    transcribe: bool = False  # no text subtitles: transcribe the audio (slow)
    language: str = "en"  # subtitle language to prefer
    # Finding camera cuts reads every frame. Pieces of a video read side by side help
    # when one decoder can't use every core (AV1 through libaom).
    shot_pieces: Literal[1, 2, 4, 8] = 4
    hwaccel: str = ""  # an ffmpeg -hwaccel method ("auto", "cuda"...); "" decodes on the CPU

    @field_validator("steps")
    @classmethod
    def _steps(cls, v: dict[str, bool]) -> dict[str, bool]:
        return {s: bool(v.get(s, True)) for s in STEPS}


class AppsCfg(BaseModel):
    """What apps that registered (docs/APPS.md) may turn on. A module an app needs runs
    when it is free (local work); one that costs AI money (tags) runs only for the apps
    allowed here, or for every app with auto_approve_costly. analysis.steps set to false
    still turns a module off for everyone."""

    auto_approve_costly: bool = False
    approved: dict[str, list[str]] = Field(default_factory=dict)  # module -> app names
    # Catch-up for modules an app turned on (docs/APPS.md). Separate from
    # analysis.at_once so a film the person queued is never stuck behind it.
    backfill_at_once: int = Field(default=1, ge=1, le=4)
    backfill_low_priority: bool = True  # nice(10) / BELOW_NORMAL on ffmpeg during backfill
    backfill_window_start: str = ""  # "01:00": only start backfill between these times
    backfill_window_end: str = ""  # empty = any time

    @field_validator("backfill_window_start", "backfill_window_end")
    @classmethod
    def _backfill_clock(cls, v: str) -> str:
        v = str(v or "").strip()
        if v:
            parse_clock(v)
        return v

    @field_validator("approved")
    @classmethod
    def _approved(cls, v: dict[str, list[str]]) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for mod, names in (v or {}).items():
            if mod not in STEPS:
                raise ValueError(f"unknown module {mod!r}")
            keep = sorted({str(n).strip().lower() for n in names or [] if str(n).strip()})
            if keep:
                out[mod] = keep
        return out


class CataloguesCfg(BaseModel):
    tmdb_api_key: str = Secret()


class FFmpegCfg(BaseModel):
    binary: str = "ffmpeg"
    probe_binary: str = "ffprobe"


# config.yaml layout steps (config_version is their count): each takes the raw file at
# version N-1 and returns it at version N. Never edit a released step; append one.
def _m1(raw: dict[str, Any]) -> dict[str, Any]:
    return raw  # 1: the first numbered layout (files from 0.2.0 and before have none)


READ_ONLY_HTTP = (
    "server.data_dir",
    "server.host",
    "server.port",
    "server.allowed_hosts",
    "server.trust_localhost",
    "server.trusted_proxies",
    "server.outbound_allow",
    # Where outbound calls go (and so who sees the Plex token): config.yaml
    # or MARCARR_PROXY only.
    "network.proxy",
    "network.proxy_bypass_local",
    "ffmpeg.binary",
    "ffmpeg.probe_binary",
)


class Config(ConfigBase):
    ENV_FIELDS = ENV_FIELDS
    READ_ONLY = READ_ONLY_HTTP
    SECRET_MAPS = ("ai.keys",)
    OPAQUE = ("analysis.steps", "apps.approved")
    # A saved secret is only sent to the address it was saved with.
    SECRET_TARGETS = {"plex.url": ("plex.token",), "ai.base_url": ("ai.api_key",)}
    # Shown by GET /settings, not stored: sent back by the Settings page, then dropped.
    ECHOED = ("faces.models", "places")
    CONFIG_MIGRATIONS = (_m1,)

    server: ServerCfg = Field(default_factory=ServerCfg)
    plex: PlexCfg = Field(default_factory=PlexCfg)
    labels: LabelsCfg = Field(default_factory=LabelsCfg)
    ai: AICfg = Field(default_factory=AICfg)
    research: ResearchCfg = Field(default_factory=ResearchCfg)
    tags: TagsCfg = Field(default_factory=TagsCfg)
    faces: FacesCfg = Field(default_factory=FacesCfg)
    general: GeneralCfg = Field(default_factory=GeneralCfg)
    analysis: AnalysisCfg = Field(default_factory=AnalysisCfg)
    catalogues: CataloguesCfg = Field(default_factory=CataloguesCfg)
    ffmpeg: FFmpegCfg = Field(default_factory=FFmpegCfg)
    network: NetworkCfg = Field(default_factory=NetworkCfg)
    apps: AppsCfg = Field(default_factory=AppsCfg)
    setup_done: bool = False

    @property
    def data_dir(self) -> Path:
        return Path(self.server.data_dir)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "marcarr.db"


def default_path() -> Path:
    env = os.environ.get("MARCARR_CONFIG")
    if env:
        return Path(env)
    for p in (Path("config.yaml"), Path("/config/config.yaml")):
        if p.is_file():
            return p
    return Path("config.yaml")


def env_overrides() -> dict[str, str]:
    return Config.env_overrides()


def parse(raw: dict[str, Any] | None) -> Config:
    return Config.parse(raw)


def load(path: Path | str | None = None) -> Config:
    return Config.load(Path(path) if path else default_path())


def _dump(cfg: Config) -> dict[str, Any]:
    return cfg.dump()


def save(cfg: Config, path: Path | str) -> None:
    """Write the config atomically; values that came from the environment are not written."""
    cfg.save(path)


SECRET_PATHS = Config.secret_paths()


def masked(cfg: Config) -> dict[str, Any]:
    return cfg.masked()


def merge_update(
    current: Config, incoming: dict[str, Any], *, caller: Caller = "http", view: dict[str, Any] | None = None
) -> Config:
    """Apply a settings payload (any subset of sections). A masked secret keeps
    its stored value; unknown keys and (for caller="http") read-only fields are
    refused, unless sent back exactly as `view` showed them."""
    return current.merge_update(incoming, caller=caller, view=view)

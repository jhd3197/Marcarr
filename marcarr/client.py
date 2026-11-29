"""A typed client for Marcarr's REST API (/api/v1), for apps that talk to a running
Marcarr over HTTP (Doblarr, FansCut, scripts).

    from marcarr.client import MarcarrClient

    m = MarcarrClient("http://127.0.0.1:7470", api_key="mk_...")
    for t in m.iter_titles(type="movie"):
        doc = m.analysis(t.video_id)            # the whole marcarr-analysis/1 document
    lines = m.lines(vid, start=60, end=120)     # subtitle lines in a stretch
    m.propose_tag(vid, "rain", 5332, 5390, evidence={"seen": ["rain on the window"]})
    m.run(vid, ["shots", "subtitles", "scenes"])

Replies are pydantic models that keep fields they do not know (``extra="allow"``),
so a newer Marcarr does not break an older client. Errors raise ``APIError`` (a
``marcarr.common.errors.ClientError``) with the HTTP status and Marcarr's message.
Imports with a plain ``pip install marcarr``.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
import inspect
import logging
import threading
import time
from collections.abc import Callable, Collection, Iterator, Sequence
from typing import Any, Generic, Literal, TypeVar

import requests
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import __version__
from .common.errors import ClientError

ANALYSIS_FORMAT = "marcarr-analysis/1"
DEFAULT_URL = "http://127.0.0.1:7470"

T = TypeVar("T")
_log = logging.getLogger("marcarr.client")


class Model(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


# -- shapes (ui/src/api/types.ts is the contract) ---------------------------------------
class StateLine(Model):
    kind: str = ""
    text: str = ""
    progress: float | None = None


class TagRef(Model):
    id: str
    tag: str
    name: str = ""
    family: str | None = None
    status: Literal["proposed", "accepted", "rejected"] | str = "proposed"


class EvidenceAt(Model):
    text: str
    at: float | None = None


class Evidence(Model):
    heard: list[EvidenceAt | str] = Field(default_factory=list)
    seen: list[EvidenceAt | str] = Field(default_factory=list)


class Tag(TagRef):
    video: str
    title: str
    start: float
    end: float
    source: str = ""
    source_detail: str = ""
    confidence: float | None = None
    people: list[str] = Field(default_factory=list)
    mentioned: list[str] = Field(default_factory=list)
    evidence: Evidence = Field(default_factory=Evidence)
    summary: str = ""
    created_at: str = ""
    updated_at: str = ""


class TitleSummary(Model):
    id: str
    type: Literal["movie", "show", "episode"] | str
    name: str
    year: int | None = None
    duration: float | None = None
    poster: str | None = None
    videos: int = 0
    analysed: bool = False
    to_review: int = 0
    steps: dict[str, str] | None = None
    state: StateLine | None = None
    collection: str | None = None
    season: int | None = None
    episode: int | None = None
    video_id: str | None = None
    tags: list[TagRef] | None = None


class Page(Model, Generic[T]):
    total: int
    page: int | None = None
    items: list[T]
    counts: dict[str, int] | None = None


class Shot(Model):
    start: float
    end: float


class Line(Model):
    start: float
    end: float
    text: str = ""


class Scene(Model):
    n: int
    start: float
    end: float
    shots: int = 0
    people: list[str] = Field(default_factory=list)
    seen: list[str] = Field(default_factory=list)
    speakers: list[str] = Field(default_factory=list)
    mentioned: list[str] = Field(default_factory=list)
    tags: list[TagRef] = Field(default_factory=list)
    place: str | None = None
    place_name: str | None = None
    summary: str = ""
    still: str = ""
    spoiler: bool = False
    uncertain: bool = False
    to_review: int = 0


class Face(Model):
    id: str
    video: str
    person: str | None = None
    at: float
    score: float = 0.0
    box: tuple[float, float, float, float] | None = None
    confirmed: bool | None = None
    still: str = ""


class Signal(Model):
    signal: str
    start: float
    end: float


class Webhook(Model):
    id: str
    url: str
    events: list[str] = Field(default_factory=list)
    enabled: bool = True
    state: str = ""
    secret: str | None = None  # the signing secret: only when made or renewed


class RunResult(Model):
    queued: Any = None  # a list of steps for a video, a count for a title


class Job(Model):
    """GET /jobs: one queued, running or finished job."""

    id: str
    kind: str  # analyse, scan, labels, face_models, compare, research
    title: str = ""
    status: Literal["queued", "running", "done", "failed", "cancelled"] | str = "queued"
    progress: float = 0.0
    message: str = ""
    lane: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)
    phase: dict[str, Any] = Field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""

    @property
    def active(self) -> bool:
        return self.status in ("queued", "running")


class CustomTagScope(Model):
    title: str
    name: str = ""
    type: str | None = None
    year: int | None = None


class CustomTag(Model):
    """A tag of "My tags": made by the person (or an app with the admin key)."""

    id: str
    name: str
    family: str | None = None
    hint: str = ""
    see: list[str] = Field(default_factory=list)
    hear: list[str] = Field(default_factory=list)
    subjective: bool = False
    label: bool = False
    off: bool = False
    counts: dict[str, int] = Field(default_factory=dict)
    custom: bool = True
    scope: CustomTagScope | None = None  # None: the whole library
    retired: bool = False
    created_at: str = ""


class CustomTagDeleted(Model):
    deleted: bool  # True: gone. False: scenes had it, so it was retired instead
    retired: bool
    tag: CustomTag | None = None


class CutRange(Model):
    """Footage one cut of a film has and another lacks."""

    id: str
    title_id: str
    edition: str = ""  # the cut that has the footage
    base: str = ""  # the cut that lacks it
    kind: str = "added"  # added, removed, changed, ...
    video_id: str | None = None  # the times are on this version; None: as published
    start: float | None = None
    end: float | None = None
    extra: float | None = None  # seconds this cut adds here
    status: Literal["proposed", "accepted", "rejected"] | str = "proposed"
    source: str = ""
    source_kind: str = ""  # person, compare, research or an app's name
    rough: bool = False
    confidence: float | None = None
    note: str = ""
    evidence: list[str] = Field(default_factory=list)
    created_at: str = ""


class CutVersion(Model):
    id: str
    edition: str = ""
    guessed: bool = False
    named: str = ""
    duration: float | None = None
    file: str = ""
    in_plex: bool = True
    current: bool = False
    audio: list[str] = Field(default_factory=list)
    steps_done: int = 0
    has_shots: bool = False


class TitleCuts(Model):
    """GET /titles/{id}/cuts: a film's versions and what differs between them."""

    title: dict[str, Any]
    versions: list[CutVersion] = Field(default_factory=list)
    ranges: list[CutRange] = Field(default_factory=list)
    compare: dict[str, Any] | None = None
    research: list[dict[str, Any]] = Field(default_factory=list)
    can: dict[str, str | None] = Field(default_factory=dict)


# the analysis document
class RegisteredApp(Model):
    name: str
    version: str = ""
    needs: list[str] = Field(default_factory=list)
    base_url: str = ""
    webhook_url: str = ""
    webhook_progress: bool = False  # modules.changed calls carry the backfill progress
    source: str = "http"  # or "entry_point"
    status: str = "active"  # or "stale"
    first_seen: str | None = None
    last_seen: str | None = None


class ModuleStatus(Model):
    """One module an app needs, in the register reply."""

    status: str  # available, missing_extra, unknown
    extras: list[str] = Field(default_factory=list)
    install: str = ""
    enabled: bool = False  # it will run for this app now
    state: str = ""  # on, needs_approval, forced_off, unavailable, blocked, off
    detail: str = ""
    effective: str = ""  # state, or "degraded": on, but an input it can do without is off
    reason: str = ""  # why effective is what it is
    blocked_by: list[str] = Field(default_factory=list)  # steps it cannot do without
    degraded_by: list[str] = Field(default_factory=list)  # inputs it runs without


class AppProgress(Model):
    """How far the library is for an app's modules (videos x modules)."""

    needs: list[str] = Field(default_factory=list)
    total: int = 0
    done: int = 0
    left: int = 0
    percent: float = 100.0


class Registration(Model):
    app: RegisteredApp
    modules: dict[str, ModuleStatus] = Field(default_factory=dict)
    heartbeat_seconds: int = 21600
    stale_after_seconds: int = 604800
    progress: AppProgress | None = None
    webhook_secret: str = ""  # signs the modules.changed calls to webhook_url


class AppModules(Model):
    """GET /apps/{name}/modules: the register reply's module part, without registering."""

    app: RegisteredApp
    modules: dict[str, ModuleStatus] = Field(default_factory=dict)
    progress: AppProgress | None = None


class ModuleInfo(Model):
    """GET /modules: whether a module runs, and why."""

    module: str
    costly: bool = False
    settings: bool = False
    on: bool = False
    state: str = "off"
    detail: str = ""
    requested_by: list[str] = Field(default_factory=list)
    waiting_for_approval: list[str] = Field(default_factory=list)
    approved_for: list[str] = Field(default_factory=list)
    backfill: str = ""
    effective: str = "off"
    reason: str = ""
    blocked_by: list[str] = Field(default_factory=list)
    degraded_by: list[str] = Field(default_factory=list)


class AnalysisTitle(Model):
    id: str
    name: str
    year: int | None = None
    type: str = ""
    season: int | None = None
    episode: int | None = None


class AnalysisVideo(Model):
    id: str
    duration: float | None = None
    width: int | None = None
    height: int | None = None
    edition: str = ""
    content_key: str | None = None


class AnalysisScene(Model):
    n: int
    start: float
    end: float
    people: list[str] = Field(default_factory=list)
    seen: list[str] = Field(default_factory=list)
    speakers: list[str] = Field(default_factory=list)
    mentioned: list[str] = Field(default_factory=list)
    place: str | None = None
    summary: str = ""
    still: str = ""
    tags: list[str] = Field(default_factory=list)  # kept tag names


class AnalysisPerson(Model):
    id: str
    actor: str = ""
    character: str = ""
    photo: str | None = None
    manual: bool = False


class AnalysisFace(Model):
    person: str | None = None
    at: float
    score: float = 0.0
    confirmed: bool | int | None = None


class Analysis(Model):
    """GET /videos/{id}/analysis: everything Marcarr knows about one video."""

    format: str = ANALYSIS_FORMAT
    title: AnalysisTitle
    video: AnalysisVideo
    steps: dict[str, str] = Field(default_factory=dict)
    shots: list[tuple[float, float]] = Field(default_factory=list)
    subtitles: list[Line] = Field(default_factory=list)
    scenes: list[AnalysisScene] = Field(default_factory=list)
    tags: list[Tag] = Field(default_factory=list)
    signals: list[Signal] = Field(default_factory=list)
    people: list[AnalysisPerson] = Field(default_factory=list)
    faces: list[AnalysisFace] = Field(default_factory=list)


# -- errors -----------------------------------------------------------------------------
class APIError(ClientError):
    """Marcarr refused or failed a call. ``status`` is the HTTP status (None when it
    could not be reached); ``detail`` is Marcarr's own message."""

    def __init__(self, message: str, status: int | None = None, detail: str = "",
                 retry_after: str | None = None):
        super().__init__(message, status, retry_after)
        self.detail = detail


class RegistrationStopped(APIError):
    """register_app(stop=...) was set while it was still trying (``status`` is None)."""

    def __init__(self, message: str = "registration stopped before Marcarr answered"):
        super().__init__(message, None)


def verify_signature(body: bytes, secret: str, header: str | None) -> bool:
    """True when ``X-Marcarr-Signature`` (``sha256=<hex>``) matches the raw request
    body for the webhook's secret. Compare before parsing the JSON."""
    if not header or not header.startswith("sha256=") or not secret:
        return False
    want = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, header.removeprefix("sha256="))


def verify_webhook(body: bytes, secret: str, headers: Any, *, tolerance: float = 300,
                   now: float | None = None) -> bool:
    """True when a webhook call is Marcarr's and fresh: ``X-Marcarr-Signature-V2``
    (``sha256=<hmac(secret, "<timestamp>.<body>")>``) matches the raw body and
    ``X-Marcarr-Timestamp`` is within ``tolerance`` seconds, so a captured call cannot
    be replayed later. ``headers`` is any mapping (case-insensitive ones included)."""
    def get(name: str) -> str:
        for k in (name, name.lower()):
            v = headers.get(k) if hasattr(headers, "get") else None
            if v:
                return str(v)
        return ""

    ts, sig = get("X-Marcarr-Timestamp"), get("X-Marcarr-Signature-V2")
    if not secret or not ts.isdigit() or not sig.startswith("sha256="):
        return False
    if abs((time.time() if now is None else now) - int(ts)) > tolerance:
        return False
    want = hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, sig.removeprefix("sha256="))


# -- the client -------------------------------------------------------------------------
class MarcarrClient:
    max_retries = 2
    backoff = 0.5

    def __init__(self, base_url: str = DEFAULT_URL, api_key: str | None = None, *,
                 timeout: float = 30, session: requests.Session | None = None,
                 user_agent: str | None = None, max_retries: int | None = None):
        """`session` may be any requests-like client (a requests.Session, or in tests a
        Starlette TestClient). The timeout is only passed to a real requests.Session:
        other clients use their own (TestClient warns about a per-call timeout)."""
        url = base_url.rstrip("/")
        self.api = url if url.endswith("/api/v1") else f"{url}/api/v1"
        self.timeout = timeout
        if max_retries is not None:
            self.max_retries = max_retries
        self.session = session if session is not None else requests.Session()
        self.session.headers.setdefault("Accept", "application/json")
        self.session.headers["User-Agent"] = user_agent or f"marcarr-client/{__version__}"
        if api_key:
            self.session.headers["X-Api-Key"] = api_key

    # -- transport ----------------------------------------------------------------------
    def request(self, method: str, path: str, *, params: dict[str, Any] | None = None,
                json: Any = None) -> Any:
        """One call; GETs are retried on timeouts, 429 and 5xx. Returns the JSON
        reply (None for 204)."""
        params = {k: v for k, v in (params or {}).items() if v is not None}
        tries = self.max_retries + 1 if method == "GET" else 1
        for attempt in range(tries):
            try:
                return self._once(method, path, params, json)
            except APIError as exc:
                transient = exc.status is None or exc.status == 429 or exc.status >= 500
                if not transient or attempt == tries - 1:
                    raise
                delay = self.backoff * 2**attempt
                if exc.retry_after and exc.retry_after.isdigit():
                    delay = max(delay, float(exc.retry_after))
                time.sleep(min(delay, 30.0))
        raise AssertionError("unreachable")  # pragma: no cover

    def _once(self, method: str, path: str, params: dict[str, Any], json: Any) -> Any:
        try:
            extra: dict[str, Any] = (
                {"timeout": self.timeout} if isinstance(self.session, requests.Session) else {})
            r = self.session.request(method, f"{self.api}{path}", params=params, json=json,
                                     **extra)
        except requests.RequestException as exc:
            raise APIError(f"Marcarr unreachable: {exc.__class__.__name__}") from exc
        if r.status_code >= 400:
            detail = ""
            try:
                body = r.json()
                detail = str(body.get("detail", "")) if isinstance(body, dict) else ""
            except ValueError:
                detail = (r.text or "")[:200]
            raise APIError(f"Marcarr returned HTTP {r.status_code}" + (f": {detail}" if detail else ""),
                           r.status_code, detail, r.headers.get("Retry-After"))
        if r.status_code == 204 or not r.content:
            return None
        try:
            return r.json()
        except ValueError as exc:
            raise APIError("Marcarr sent a non-JSON reply", r.status_code) from exc

    def _get(self, path: str, **params: Any) -> Any:
        return self.request("GET", path, params=params)

    @staticmethod
    def _range(start: float | None, end: float | None) -> dict[str, Any]:
        return {"from": start, "to": end}

    # -- service ------------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        """Version, queue, AI spend, Plex state."""
        return dict(self._get("/status"))

    def vocabulary(self) -> dict[str, Any]:
        """The tag list (families and tags), as Marcarr serves it."""
        return dict(self._get("/tags/vocabulary"))

    # -- titles -------------------------------------------------------------------------
    def titles(self, *, type: str | None = None, q: str = "", filter: str = "all",
               analysed: bool | None = None, parent: str | None = None, season: int | None = None,
               page: int = 1, per_page: int = 100) -> Page[TitleSummary]:
        data = self._get("/titles", type=type, q=q or None, filter=filter, analysed=analysed,
                         parent=parent, season=season, page=page, per_page=per_page)
        return Page[TitleSummary].model_validate(data)

    def iter_titles(self, **kw: Any) -> Iterator[TitleSummary]:
        """Every title matching the filters of titles(), page by page."""
        page, per_page = 1, int(kw.pop("per_page", 200))
        while True:
            got = self.titles(page=page, per_page=per_page, **kw)
            yield from got.items
            if page * per_page >= got.total or not got.items:
                return
            page += 1

    def title(self, tid: str) -> dict[str, Any]:
        """A title with its videos, cast and steps (the Title page's data)."""
        return dict(self._get(f"/titles/{tid}"))

    def video(self, vid: str) -> dict[str, Any]:
        return dict(self._get(f"/videos/{vid}"))

    # -- what is in a video -------------------------------------------------------------
    def analysis(self, vid: str) -> Analysis:
        return Analysis.model_validate(self._get(f"/videos/{vid}/analysis"))

    def shots(self, vid: str, start: float | None = None, end: float | None = None) -> list[Shot]:
        data = self._get(f"/videos/{vid}/shots", **self._range(start, end))
        return [Shot.model_validate(x) for x in data["items"]]

    def lines(self, vid: str, start: float | None = None, end: float | None = None) -> list[Line]:
        data = self._get(f"/videos/{vid}/lines", **self._range(start, end))
        return [Line.model_validate(x) for x in data["items"]]

    def scenes(self, vid: str, start: float | None = None, end: float | None = None, *,
               tag: str | None = None, review: bool | None = None) -> list[Scene]:
        data = self._get(f"/videos/{vid}/scenes", **self._range(start, end), tag=tag, review=review)
        return [Scene.model_validate(x) for x in data["items"]]

    def scene(self, vid: str, n: int) -> dict[str, Any]:
        return dict(self._get(f"/videos/{vid}/scenes/{n}"))

    def faces(self, vid: str, *, person: str | None = None,
              confirmed: bool | None = None) -> list[Face]:
        data = self._get(f"/videos/{vid}/faces", person=person, confirmed=confirmed)
        return [Face.model_validate(x) for x in data["items"]]

    def signals(self, vid: str, signal: str | None = None) -> list[Signal]:
        data = self._get(f"/videos/{vid}/signals", signal=signal)
        return [Signal.model_validate(x) for x in data["items"]]

    def tags(self, vid: str, *, status: str = "accepted", family: str | None = None,
             source: str | None = None) -> list[Tag]:
        """A video's tags. status: "accepted" (default), "proposed", "rejected" or "all"."""
        data = self._get(f"/videos/{vid}/tags", status=status, family=family, source=source)
        return [Tag.model_validate(x) for x in data["items"]]

    def search_scenes(self, *, tags: Sequence[str] = (), person: str | None = None,
                      q: str | None = None, **params: Any) -> dict[str, Any]:
        """Scenes across the library with these tags / this person / these words."""
        return dict(self._get("/search/scenes", tags=",".join(tags) or None, person=person,
                              q=q, **params))

    # -- asking for work ----------------------------------------------------------------
    def run(self, vid: str, steps: Sequence[str] | None = None) -> RunResult:
        """Queue steps for a video (none = whatever is not done)."""
        body = {"steps": list(steps)} if steps else {}
        return RunResult.model_validate(self.request("POST", f"/videos/{vid}/run", json=body))

    def run_title(self, tid: str, steps: Sequence[str] | None = None) -> RunResult:
        """Queue a film, or every episode of a show."""
        body = {"steps": list(steps)} if steps else {}
        return RunResult.model_validate(self.request("POST", f"/titles/{tid}/run", json=body))

    def propose_tag(self, vid: str, tag: str | Sequence[str], start: float, end: float, *,
                    evidence: dict[str, Any] | None = None, people: Sequence[str] = (),
                    mentioned: Sequence[str] = (), confidence: float | None = None,
                    summary: str = "", snap: bool = True) -> list[Tag]:
        """Propose one tag (or several over the same stretch) for review. The source is
        the API key's app. Returns the tags as stored (times snapped to cuts)."""
        body: dict[str, Any] = {"start": start, "end": end, "snap": snap, "summary": summary,
                                "people": list(people), "mentioned": list(mentioned),
                                "evidence": evidence or {}}
        if isinstance(tag, str):
            body["tag"] = tag
        else:
            body["tags"] = list(tag)
        if confidence is not None:
            body["confidence"] = confidence
        out = self.request("POST", f"/videos/{vid}/tags", json=body)
        return [Tag.model_validate(x) for x in (out if isinstance(out, list) else [out])]

    # -- reviewing tags (scope "review") ------------------------------------------------
    def accept_tag(self, tid: str) -> Tag:
        """Keep a tag (status "accepted"); sends tag.kept."""
        return Tag.model_validate(self.request("POST", f"/tags/{tid}/keep"))

    def reject_tag(self, tid: str) -> Tag:
        """Drop a tag (status "rejected"); sends tag.dropped. It stays, so it is not
        proposed again."""
        return Tag.model_validate(self.request("POST", f"/tags/{tid}/drop"))

    def reset_tag(self, tid: str) -> Tag:
        """Back to "proposed"."""
        return Tag.model_validate(self.request("POST", f"/tags/{tid}/undo"))

    def set_tag_status(self, tid: str, status: str) -> Tag:
        """accepted / rejected / proposed, by name."""
        verb = {"accepted": "keep", "rejected": "drop", "proposed": "undo"}.get(status)
        if verb is None:
            raise ValueError("status is accepted, rejected or proposed")
        return Tag.model_validate(self.request("POST", f"/tags/{tid}/{verb}"))

    def bulk_tags(self, ids: Sequence[str], action: Literal["keep", "drop", "undo"]) -> int:
        """Keep, drop or undo many tags at once; the number changed."""
        out = self.request("POST", "/tags/bulk", json={"ids": list(ids), "action": action})
        return int(out.get("changed", 0))

    def edit_tag(self, tid: str, *, start: float | None = None, end: float | None = None,
                 tag: str | None = None, people: Sequence[str] | None = None,
                 mentioned: Sequence[str] | None = None, summary: str | None = None) -> Tag:
        """Move or relabel a tag; only the fields given change."""
        body: dict[str, Any] = {}
        for k, v in (("start", start), ("end", end), ("tag", tag), ("summary", summary)):
            if v is not None:
                body[k] = v
        if people is not None:
            body["people"] = list(people)
        if mentioned is not None:
            body["mentioned"] = list(mentioned)
        return Tag.model_validate(self.request("PATCH", f"/tags/{tid}", json=body))

    def delete_tag(self, tid: str) -> None:
        self.request("DELETE", f"/tags/{tid}")

    # -- My tags (the person's own list) ------------------------------------------------
    def my_tags(self) -> list[CustomTag]:
        """The custom tags ("My tags"), retired ones included. Any key may read them."""
        return [CustomTag.model_validate(x) for x in self._get("/tags").get("mine") or []]

    def add_my_tag(self, name: str, *, id: str | None = None, family: str | None = None,
                   hint: str = "", see: Sequence[str] = (), hear: Sequence[str] = (),
                   scope: str | None = None) -> CustomTag:
        """Add a tag to "My tags". scope: a movie's or show's title id (None: the whole
        library). Needs the admin key or the "propose" scope (PATCH and DELETE stay
        admin-only: an app key gets 403)."""
        body: dict[str, Any] = {"name": name, "hint": hint, "see": list(see),
                                "hear": list(hear), "scope": scope}
        if id is not None:
            body["id"] = id
        if family is not None:
            body["family"] = family
        return CustomTag.model_validate(self.request("POST", "/tags/mine", json=body))

    def edit_my_tag(self, tag: str, **fields: Any) -> CustomTag:
        """Change name, family, hint, see, hear, scope or retired (False brings a retired
        tag back)."""
        return CustomTag.model_validate(self.request("PATCH", f"/tags/mine/{tag}", json=fields))

    def delete_my_tag(self, tag: str) -> CustomTagDeleted:
        """Removes a tag no scene has; one that scenes have is retired instead."""
        return CustomTagDeleted.model_validate(self.request("DELETE", f"/tags/mine/{tag}"))

    # -- apps ---------------------------------------------------------------------------
    def register_app(self, name: str, needs: Sequence[str] = (), *, version: str = "",
                     base_url: str = "", webhook_url: str = "",
                     port: int | None = None, webhook_progress: bool = False) -> Registration:
        """Tell Marcarr who this app is and which modules it needs (key scope
        "apps:register"). Idempotent: send it again as the heartbeat. See
        :func:`register_app` for a heartbeat thread.

        base_url="auto" with `port`: Marcarr uses the address the call comes from. A
        webhook_url that starts with "/" is joined to base_url. webhook_progress=True: the
        modules.changed calls to webhook_url also carry the app's backfill progress."""
        body: dict[str, Any] = {"name": name, "version": version, "needs": list(needs),
                                "base_url": base_url, "webhook_url": webhook_url}
        if port is not None:
            body["port"] = port
        if webhook_progress:
            body["webhook_progress"] = True
        reply = self.request("POST", "/apps/register", json=body)
        try:
            return Registration.model_validate(reply)
        except ValidationError as exc:  # a 200 that is not Marcarr's register reply
            raise APIError("Marcarr's register reply was not understood (is this Marcarr, and "
                           "a version with the app registry?)", 200) from exc

    def app_modules(self, name: str) -> AppModules:
        """An app's modules as the register reply would say (its own apps:register key
        may read this)."""
        return AppModules.model_validate(self._get(f"/apps/{name}/modules"))

    def remove_app(self, name: str) -> None:
        """Forget an app (the person, or the app's own apps:register key)."""
        self.request("DELETE", f"/apps/{name}")

    def backfill(self) -> dict[str, Any]:
        """Catch-up state and progress per module and per app."""
        return dict(self._get("/backfill"))

    def apps(self) -> list[RegisteredApp]:
        return [RegisteredApp.model_validate(x) for x in self._get("/apps")]

    def modules(self) -> list[ModuleInfo]:
        return [ModuleInfo.model_validate(x) for x in self._get("/modules")]

    # -- jobs ---------------------------------------------------------------------------
    def jobs(self, *, status: str | None = None, limit: int = 50) -> list[Job]:
        """Newest first. status: queued, running, done, failed or cancelled. limit: up to 500."""
        return [Job.model_validate(x) for x in self._get("/jobs", status=status, limit=limit)]

    def job(self, jid: str, *, limit: int = 500) -> Job | None:
        """One job by id, from the newest `limit` (None once it is older or pruned)."""
        return next((j for j in self.jobs(limit=limit) if j.id == jid), None)

    def cancel_job(self, jid: str) -> Job:
        """Cancel a queued or running job (scope "run")."""
        return Job.model_validate(self.request("POST", f"/jobs/{jid}/cancel"))

    # -- cuts: what one version of a film has that another lacks -------------------------
    def cuts(self, tid: str) -> TitleCuts:
        return TitleCuts.model_validate(self._get(f"/titles/{tid}/cuts"))

    def add_cut(self, tid: str, *, edition: str, base: str = "", kind: str = "added",
                video: str | None = None, start: float | None = None,
                end: float | None = None, extra: float | None = None,
                confidence: float | None = None, note: str = "",
                evidence: Sequence[str] = ()) -> CutRange:
        """Mark footage `edition` has and `base` lacks (scope "propose"). An app's mark
        waits for review."""
        body: dict[str, Any] = {"edition": edition, "base": base, "kind": kind, "note": note,
                                "evidence": list(evidence)}
        for k, v in (("video", video), ("start", start), ("end", end), ("extra", extra),
                     ("confidence", confidence)):
            if v is not None:
                body[k] = v
        return CutRange.model_validate(self.request("POST", f"/titles/{tid}/cuts", json=body))

    def edit_cut(self, cid: str, **fields: Any) -> CutRange:
        """Change status, start, end, note, edition, base, kind or video_id (scope "review")."""
        return CutRange.model_validate(self.request("PATCH", f"/cuts/{cid}", json=fields))

    def accept_cut(self, cid: str) -> CutRange:
        return self.edit_cut(cid, status="accepted")

    def reject_cut(self, cid: str) -> CutRange:
        return self.edit_cut(cid, status="rejected")

    def accept_cuts(self, tid: str, source: str | None = None) -> int:
        """Keep every proposed range of a film (of one source kind: compare, research)."""
        body = {"source": source} if source else {}
        return int(self.request("POST", f"/titles/{tid}/cuts/keep", json=body).get("kept", 0))

    def delete_cut(self, cid: str) -> None:
        self.request("DELETE", f"/cuts/{cid}")

    def compare_cuts(self, tid: str, a: str | None = None, b: str | None = None) -> dict[str, Any]:
        """Queue a comparison of two versions (none given: the shortest and the longest)."""
        body = {k: v for k, v in (("a", a), ("b", b)) if v}
        return dict(self.request("POST", f"/titles/{tid}/cuts/compare", json=body))

    def research_cuts(self, tid: str) -> dict[str, Any]:
        """Queue an AI search of what the published cuts of a film differ in (costs AI)."""
        return dict(self.request("POST", f"/titles/{tid}/cuts/research"))

    # -- webhooks (the web page's settings: not open to an API key) ----------------------
    def webhooks(self) -> list[Webhook]:
        return [Webhook.model_validate(x) for x in self._get("/webhooks")]

    def add_webhook(self, url: str, events: Sequence[str] = ()) -> Webhook:
        """Events: step.finished, video.analysed, tag.proposed, tag.kept, tag.dropped,
        labels.written (none = all)."""
        return Webhook.model_validate(self.request("POST", "/webhooks",
                                                   json={"url": url, "events": list(events)}))

    def edit_webhook(self, hid: str, *, url: str | None = None, events: Sequence[str] | None = None,
                     enabled: bool | None = None) -> Webhook:
        body = {k: v for k, v in {"url": url, "events": list(events) if events is not None else None,
                                  "enabled": enabled}.items() if v is not None}
        return Webhook.model_validate(self.request("PATCH", f"/webhooks/{hid}", json=body))

    def renew_webhook_secret(self, hid: str) -> Webhook:
        """A new signing secret (in ``.secret``, shown only now); the old one stops working."""
        return Webhook.model_validate(self.request("POST", f"/webhooks/{hid}/secret"))

    def delete_webhook(self, hid: str) -> None:
        self.request("DELETE", f"/webhooks/{hid}")

    def test_webhook(self, hid: str) -> dict[str, Any]:
        return dict(self.request("POST", f"/webhooks/{hid}/test"))


ReplyHook = Callable[..., Any]  # (reply) or (reply, handle)
AttemptHook = Callable[[int, BaseException, "float | None"], Any]


def _wants_handle(hook: Callable[..., Any]) -> bool:
    """True for a callback with a second positional parameter that has no default (or is
    named ``handle``): it is given the AppHandle too. One-argument callbacks, and ones whose
    extra parameters have defaults, get the reply alone, as before."""
    try:
        params = [p for p in inspect.signature(hook).parameters.values()
                  if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    except (TypeError, ValueError):
        return False
    return len(params) >= 2 and (params[1].default is inspect.Parameter.empty or params[1].name == "handle")


class AppHandle:
    """What :func:`register_app` returns: the latest reply, and the heartbeat thread.

    ``reply`` is Marcarr's latest answer, ``last_heartbeat`` when it came (UTC),
    ``last_error`` the last failed heartbeat (a ``BaseException``, None once one works
    again). ``on_reply``
    (settable at any time) is called with each new reply, the first included, once the
    handle is complete; a callback with a second parameter is given the handle too.

    ``fallback`` is empty, or says why the app registered without the parts Marcarr
    refused (``dropped``: "base_url", "webhook_url"): then no modules.changed calls come,
    and the heartbeat keeps registering without them."""

    def __init__(self, client: MarcarrClient, manifest: dict[str, Any], reply: Registration,
                 interval: float | None, *, on_reply: ReplyHook | None = None,
                 on_attempt_failed: AttemptHook | None = None,
                 stop: threading.Event | None = None, fallback: str = "",
                 dropped: Sequence[str] = ()):
        self.client = client
        self.manifest = manifest
        self.reply = reply
        self.last_error: BaseException | None = None
        self.last_heartbeat: _dt.datetime = _dt.datetime.now(_dt.UTC)
        self.on_reply = on_reply
        self.on_attempt_failed = on_attempt_failed
        self._heartbeat_failures = 0
        self.fallback = fallback
        self.dropped: tuple[str, ...] = tuple(dropped)
        self._stop = stop if stop is not None else threading.Event()
        self.thread: threading.Thread | None = None
        if interval is not None:
            self.thread = threading.Thread(target=self._beat, args=(interval,), daemon=True,
                                           name=f"marcarr-heartbeat-{reply.app.name}")
            self.thread.start()
        self._tell(reply)  # last: the handle is whole, so the callback may use it

    def _tell(self, reply: Registration) -> None:
        hook = self.on_reply
        if hook is None:
            return
        try:
            if _wants_handle(hook):
                hook(reply, self)
            else:
                hook(reply)
        except Exception:  # noqa: BLE001 - the app's callback must not stop the heartbeat
            _log.exception("marcarr on_reply callback failed")

    def _tell_failed(self, exc: BaseException, delay: float | None) -> None:
        hook = self.on_attempt_failed
        if hook is None:
            return
        try:
            hook(self._heartbeat_failures, exc, delay)
        except Exception:  # noqa: BLE001 - the app's callback must not stop the heartbeat
            _log.exception("marcarr on_attempt_failed callback failed")

    def _commit_beat(self) -> Registration:
        self.reply = self.client.register_app(**self.manifest)
        self.last_error = None
        self._heartbeat_failures = 0
        self.last_heartbeat = _dt.datetime.now(_dt.UTC)
        self._tell(self.reply)
        return self.reply

    def beat(self) -> Registration:
        """Send the heartbeat now. On failure, ``last_error`` is set and then the
        error is re-raised; ``on_attempt_failed`` is called with next_delay None
        (this call is not automatically retried)."""
        try:
            return self._commit_beat()
        except Exception as exc:  # noqa: BLE001 - recorded, then re-raised
            self.last_error = exc
            self._heartbeat_failures += 1
            self._tell_failed(exc, None)
            raise

    def _beat(self, interval: float) -> None:
        wait = interval
        while not self._stop.wait(wait):
            try:
                self._commit_beat()
                wait = interval
            except Exception as exc:  # noqa: BLE001 - keep beating; Marcarr may be restarting
                self.last_error = exc
                self._heartbeat_failures += 1
                wait = min(interval, 300.0)
                _log.warning("marcarr heartbeat failed (retrying in %.0fs): %s", wait, exc)
                self._tell_failed(exc, wait)

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def stop(self) -> None:
        self._stop.set()
        if self.thread is not None and self.thread is not threading.current_thread():
            self.thread.join(timeout=5)

    def __enter__(self) -> AppHandle:
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop()


def _one_line(text: object) -> str:
    return " ".join(str(text).split())[:300]


def _callback_parts(manifest: dict[str, Any]) -> list[str]:
    """What a refused registration can be retried without: an "auto" base_url and the
    webhook_url (an explicit base_url is kept)."""
    out = []
    if str(manifest.get("base_url", "")).strip().lower() == "auto":
        out.append("base_url")
    if str(manifest.get("webhook_url", "")).strip():
        out.append("webhook_url")
    return out


def _first_register(c: MarcarrClient, manifest: dict[str, Any], retries: int | None,
                    backoff: float, max_backoff: float, retry_statuses: Collection[int],
                    stop: threading.Event | None = None,
                    on_attempt_failed: AttemptHook | None = None,
                    fallback: bool = True) -> tuple[Registration, dict[str, Any], str, list[str]]:
    """The first registration: (reply, the manifest that worked, fallback reason, dropped)."""
    failed = 0     # every failed call, for the callback
    retried = 0    # the ones that count against `retries` and set the backoff
    reason = ""
    dropped: list[str] = []

    def tell(exc: APIError, delay: float | None) -> None:
        if on_attempt_failed is None:
            return
        try:
            on_attempt_failed(failed, exc, delay)
        except Exception:  # noqa: BLE001 - the app's callback must not break registering
            _log.exception("marcarr on_attempt_failed callback failed")

    while True:
        if stop is not None and stop.is_set():
            raise RegistrationStopped()
        try:
            return c.register_app(**manifest), manifest, reason, dropped
        except APIError as exc:
            failed += 1
            st = exc.status
            parts = _callback_parts(manifest)
            if fallback and st in (400, 422) and parts:
                reason = (f"Marcarr refused the registration with {', '.join(parts)} "
                          f"({_one_line(exc.detail or exc)}); registered without "
                          f"{'it' if len(parts) == 1 else 'them'}")
                _log.warning("marcarr: %s", reason)
                dropped = parts
                manifest = {**manifest, **{k: "" for k in parts}}
                if "base_url" in parts:
                    manifest.pop("port", None)  # port only exists to go with base_url="auto"
                tell(exc, 0.0)
                continue
            again = st is None or st == 429 or st >= 500 or st in retry_statuses
            if retries is None and st is not None and (st < 300 or st == 404):
                again = True  # not JSON (a proxy, a page) or no such route (an older Marcarr)
            if not again or (retries is not None and retried >= retries):
                tell(exc, None)
                raise
            delay = backoff * 2**retried
            if exc.retry_after and exc.retry_after.isdigit():
                delay = max(delay, float(exc.retry_after))
            delay = min(delay, max_backoff)
            _log.warning("marcarr register failed (%s); trying again in %.0fs", exc, delay)
            tell(exc, delay)
            retried += 1
            if stop is None:
                time.sleep(delay)
            elif stop.wait(delay):
                raise RegistrationStopped() from exc


def register_app(name: str, needs: Sequence[str] = (), *, url: str = DEFAULT_URL,
                 api_key: str | None = None, client: MarcarrClient | None = None,
                 version: str = "", base_url: str = "", webhook_url: str = "",
                 port: int | None = None, webhook_progress: bool = False,
                 heartbeat: bool = False, interval: float | None = None,
                 timeout: float | None = None, retries: int | None = 3,
                 backoff: float = 1.0, max_backoff: float = 60.0,
                 retry_statuses: Collection[int] = (),
                 on_reply: ReplyHook | None = None,
                 on_attempt_failed: AttemptHook | None = None,
                 stop: threading.Event | None = None, fallback: bool = True) -> AppHandle:
    """Register an app with Marcarr (docs/APPS.md) and, with ``heartbeat=True``, keep
    it registered from a daemon thread: every ``interval`` seconds, by default what
    Marcarr asks for (6 hours). A failed heartbeat is logged and retried within 5
    minutes.

    The first call is retried when Marcarr cannot be reached, times out, is busy (429)
    or fails (5xx): up to ``retries`` times (None: until it works, for a background
    thread), waiting ``backoff`` seconds and doubling up to ``max_backoff``. With
    ``retries=None`` a reply that is not JSON (a proxy or login page) and a 404 (a
    Marcarr older than the app registry) are retried too, as they may be a start in
    progress or an upgrade. A refusal is raised at once as ``APIError``: 401 (wrong key),
    403 (the key lacks the apps:register scope), 409 (the name belongs to another key),
    400 (bad manifest), unless its status is in ``retry_statuses``. ``timeout`` (seconds)
    applies to every call, heartbeats included.

    ``stop``: a threading.Event; set it and the retries and the waits between them end
    at once with ``RegistrationStopped`` (a call already on the wire ends within
    ``timeout``). The handle's heartbeat uses it too, so one event stops everything;
    handle.stop() sets it.

    ``on_attempt_failed(attempt, error, next_delay)`` is called after each failed call
    (attempt counts from 1; error is a ``BaseException``, typically ``APIError``;
    next_delay is the wait before the next one, 0.0 for the fallback below, None when
    it gives up and raises). The same callback is also used for failed heartbeats
    (attempt counts from 1 after a successful beat, or after construction; next_delay
    is the wait before the next automatic beat, or None when you called ``beat()``
    yourself; error is whatever the heartbeat raised).

    ``on_reply(reply)`` is called with each reply, the first once the handle is whole;
    a callback taking a second parameter is called ``(reply, handle)``.

    ``fallback`` (default True): when Marcarr answers 400/422 to a registration that asked
    for ``base_url="auto"`` or a ``webhook_url`` (it refuses the address), register again
    without them: a warning is logged and the handle's ``fallback`` and ``dropped`` say so.
    fallback=False raises instead. ``webhook_progress=True`` asks for the app's backfill
    progress in the modules.changed calls.

        app = register_app("doblarr", ["subtitles", "scenes"], url=..., api_key=...,
                           version=__version__, heartbeat=True)
        app.reply.modules["scenes"].enabled
        ...
        app.stop()
    """
    if client is None:
        c = MarcarrClient(url, api_key, timeout=30 if timeout is None else timeout)
    else:
        c = client
        if timeout is not None:
            c.timeout = timeout
    manifest: dict[str, Any] = {"name": name, "needs": list(needs), "version": version,
                                "base_url": base_url, "webhook_url": webhook_url}
    if port is not None:
        manifest["port"] = port
    if webhook_progress:
        manifest["webhook_progress"] = True
    if heartbeat and interval is not None and interval <= 0:
        raise ValueError("interval must be more than 0 seconds")
    reply, manifest, reason, dropped = _first_register(
        c, manifest, retries, backoff, max_backoff, retry_statuses, stop, on_attempt_failed,
        fallback)
    every = None
    if heartbeat:
        every = float(interval if interval is not None else reply.heartbeat_seconds)
        if every <= 0:
            raise ValueError("interval must be more than 0 seconds")
    return AppHandle(c, manifest, reply, every, on_reply=on_reply,
                     on_attempt_failed=on_attempt_failed, stop=stop, fallback=reason,
                     dropped=dropped)


__all__ = [
    "ANALYSIS_FORMAT", "APIError", "AppHandle", "AppModules", "AppProgress", "Analysis", "AnalysisFace", "AnalysisPerson", "AnalysisScene",
    "AnalysisTitle", "AnalysisVideo", "CustomTag", "CustomTagDeleted", "CustomTagScope",
    "CutRange", "CutVersion", "Evidence", "EvidenceAt", "Face", "Job", "Line", "MarcarrClient",
    "ModuleInfo", "ModuleStatus", "Page", "RegisteredApp", "Registration", "RegistrationStopped", "RunResult", "Scene", "Shot", "Signal", "StateLine", "Tag", "TagRef", "TitleCuts",
    "TitleSummary", "Webhook", "register_app", "verify_signature", "verify_webhook",
]

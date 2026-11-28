"""marcarr.common.clients for apps built on it (Doblarr, FansCut): every verb, per-call
timeouts, typed errors, and the Plex calls Doblarr makes."""

from __future__ import annotations

import pytest
import requests
import responses

from marcarr.common.clients import BaseClient, PlexClient
from marcarr.common.errors import (
    AuthError,
    ClientConnectError,
    ClientError,
    ClientTimeoutError,
    ForbiddenError,
    NotFoundError,
    RateLimitedError,
    RemoteNotFoundError,
    ServerError,
    error_for_status,
)

S = "http://svc.test:8000"
PLEX = "http://plex.test:32400"


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr("marcarr.common.clients.base.time.sleep", slept.append)
    return slept


@responses.activate
def test_every_verb_sends_its_body_and_parses_the_reply():
    for verb in ("POST", "PUT", "PATCH", "DELETE"):
        responses.add(verb, f"{S}/thing", json={"verb": verb})
    c = BaseClient(S)
    posted = c.post("/thing", json={"a": 1})
    put = c.put("/thing", params={"x": 2})
    patched = c.patch("/thing", data=b"raw")
    deleted = c.delete("/thing")
    assert [posted, put, patched, deleted] == [{"verb": v} for v in ("POST", "PUT", "PATCH", "DELETE")]
    assert responses.calls[0].request.body == b'{"a": 1}'
    assert "x=2" in responses.calls[1].request.url
    assert responses.calls[2].request.body == b"raw"


@responses.activate
def test_reply_shapes():
    responses.get(f"{S}/empty", body="")
    responses.get(f"{S}/bin", body=b"\x00\x01")
    responses.get(f"{S}/txt", body="hello")
    responses.head(f"{S}/h", headers={"X-A": "1"})
    c = BaseClient(S)
    empty = c.get("/empty")
    raw = c.get("/bin", expect="bytes")
    text = c.get("/txt", expect="text")
    head = c.head("/h")
    nothing = c.get("/txt", expect="none")
    assert empty == {} and raw == b"\x00\x01" and text == "hello" and nothing is None
    assert head.headers["X-A"] == "1"


def test_per_call_timeout_reaches_requests(monkeypatch):
    seen: list[float] = []

    def fake(method, url, **kw):
        seen.append(kw["timeout"])
        resp = requests.Response()
        resp.status_code, resp._content = 200, b"{}"
        return resp

    c = BaseClient(S, timeout=7)
    monkeypatch.setattr(c.session, "request", fake)
    c.get("/a")
    c.get("/a", timeout=120)
    c._get("/a", timeout=3)
    c.post("/a", timeout=1.5)
    assert seen == [7, 120, 3, 1.5]


@responses.activate
@pytest.mark.parametrize(("status", "cls"), [
    (401, AuthError), (403, ForbiddenError), (404, RemoteNotFoundError),
    (429, RateLimitedError), (500, ServerError), (503, ServerError), (418, ClientError)])
def test_typed_errors(status, cls):
    responses.get(f"{S}/x", status=status)
    with pytest.raises(cls) as ei:
        BaseClient(S).get("/x")
    assert ei.value.status == status and isinstance(ei.value, ClientError)


def test_forbidden_is_not_an_auth_error_and_remote_404_is_not_ours():
    assert not issubclass(ForbiddenError, AuthError) and not issubclass(AuthError, ForbiddenError)
    assert not issubclass(RemoteNotFoundError, NotFoundError)
    assert type(error_for_status("m", 402)) is ClientError


@responses.activate
def test_403_message_says_the_credentials_work():
    responses.get(f"{S}/x", status=403)
    with pytest.raises(ForbiddenError, match="credentials were accepted"):
        BaseClient(S).get("/x")
    assert len(responses.calls) == 1


@responses.activate
def test_connection_and_timeout_errors():
    responses.get(f"{S}/down", body=requests.ConnectionError("boom"))
    responses.get(f"{S}/slow", body=requests.ReadTimeout("slow"))
    c = BaseClient(S, timeout=2)
    with pytest.raises(ClientConnectError, match="unreachable") as down:
        c.get("/down")
    with pytest.raises(ClientTimeoutError, match="within 2 s") as slow:
        c.get("/slow")
    assert down.value.status is None and slow.value.status is None
    assert len(responses.calls) == 6  # both retried (GET is idempotent)


@responses.activate
def test_post_is_not_retried_unless_asked(no_sleep):
    responses.post(f"{S}/job", status=503)
    with pytest.raises(ServerError):
        BaseClient(S).post("/job", json={})
    assert len(responses.calls) == 1
    responses.replace(responses.POST, f"{S}/job", status=503)
    with pytest.raises(ServerError):
        BaseClient(S).post("/job", json={}, retry=True)
    assert len(responses.calls) == 4


@responses.activate
def test_retry_after_is_honoured_but_capped(no_sleep):
    responses.put(f"{S}/x", status=429, headers={"Retry-After": "5"})
    responses.put(f"{S}/x", status=429, headers={"Retry-After": "9999"})
    responses.put(f"{S}/x", json={"ok": 1})
    reply = BaseClient(S).put("/x")
    assert reply == {"ok": 1}
    assert no_sleep == [5.0, BaseClient.max_wait]


# -- Plex: what Doblarr calls ----------------------------------------------------------
def _mc(**kw):
    return {"MediaContainer": kw}


@responses.activate
def test_plex_section_items_and_leaves_use_long_timeouts(monkeypatch):
    responses.get(f"{PLEX}/library/sections/1/all", json=_mc(Metadata=[{"ratingKey": "5"}]))
    responses.get(f"{PLEX}/library/metadata/5/allLeaves", json=_mc(Metadata=[{"ratingKey": "6"}]))
    p = PlexClient(PLEX, "tok")
    sent: list[float] = []
    real = p.session.request

    def spy(method, url, **kw):
        sent.append(kw["timeout"])
        return real(method, url, **kw)

    monkeypatch.setattr(p.session, "request", spy)
    items = p.section_items("1")
    leaves = p.leaves("5")
    assert items == [{"ratingKey": "5"}] and leaves == [{"ratingKey": "6"}]
    assert "includeGuids=1" in responses.calls[0].request.url
    assert sent == [120, 60]
    assert all("tok" not in c.request.url for c in responses.calls)


@responses.activate
def test_plex_image_returns_bytes_and_type():
    responses.get(f"{PLEX}/library/metadata/5/thumb/1", body=b"PNG", content_type="image/png")
    data, ctype = PlexClient(PLEX, "tok").image("/library/metadata/5/thumb/1")
    assert data == b"PNG" and ctype == "image/png"
    assert responses.calls[0].request.headers["Accept"] == "image/*"


def test_plex_external_ids_and_audio_languages():
    item = {"Guid": [{"id": "tvdb://81234"}, {"id": "tmdb://40404"}, {"id": "imdb://tt1"}],
            "Media": [{"Part": [{"Stream": [
                {"streamType": 1}, {"streamType": 2, "languageCode": "JPN"},
                {"streamType": 2}, {"streamType": 3, "languageCode": "eng"}]}]}]}
    assert PlexClient.external_ids(item) == {"tvdb": 81234, "tmdb": 40404}
    assert PlexClient.audio_languages(item) == ["jpn", "und"]
    assert PlexClient.external_ids({}) == {} and PlexClient.audio_languages({}) == []


@responses.activate
def test_plex_find_prefers_exact_title_then_year():
    responses.get(f"{PLEX}/library/sections/1/all", json=_mc(Metadata=[
        {"ratingKey": "1", "title": "Dune Part Two", "year": 2024},
        {"ratingKey": "2", "title": "Dune", "year": 1984, "Label": [{"tag": "dub"}]},
        {"ratingKey": "3", "title": "dune", "year": 2021}]))
    p = PlexClient(PLEX, "tok")
    by_year = p.find("1", 1, "Dune", 2021)
    any_year = p.find("1", 1, "Dune", None)
    assert by_year is not None and by_year["ratingKey"] == "3"
    assert any_year == {"ratingKey": "2", "title": "Dune", "year": 1984, "labels": ["dub"]}
    assert "type=1" in responses.calls[0].request.url
    responses.replace(responses.GET, f"{PLEX}/library/sections/1/all", json=_mc())
    missing = p.find("1", 1, "Nope", None)
    assert missing is None


@responses.activate
def test_plex_labels_on_a_section_item():
    responses.get(f"{PLEX}/library/sections/2/all", json=_mc(Metadata=[
        {"ratingKey": "9", "title": "Show", "year": 2001, "extra": 1}]))
    responses.put(f"{PLEX}/library/sections/2/all", body="")
    p = PlexClient(PLEX, "tok")
    tagged = p.items_with_label("2", 2, "Dubbed")
    assert tagged == [{"ratingKey": "9", "title": "Show", "year": 2001}]
    assert "label=Dubbed" in responses.calls[0].request.url
    p.add_label("2", 2, "9", "Dubbed")
    p.remove_label("2", 2, "9", "Dubbed")
    add, remove = responses.calls[1].request.url, responses.calls[2].request.url
    assert "label%5B0%5D.tag.tag=Dubbed" in add and "label.locked=1" in add and "id=9" in add
    assert "label%5B%5D.tag.tag-=Dubbed" in remove


@responses.activate
def test_plex_refresh_item_falls_back_to_post():
    responses.put(f"{PLEX}/library/metadata/9/refresh", status=405)
    responses.post(f"{PLEX}/library/metadata/9/refresh", body="")
    PlexClient(PLEX, "tok").refresh_item("9")
    assert [c.request.method for c in responses.calls] == ["PUT", "POST"]
    responses.replace(responses.PUT, f"{PLEX}/library/metadata/9/refresh", status=401)
    with pytest.raises(AuthError):
        PlexClient(PLEX, "tok").refresh_item("9")


@responses.activate
def test_plex_refresh_section_is_not_retried():
    responses.put(f"{PLEX}/library/sections/1/refresh", status=500)
    with pytest.raises(ServerError):
        PlexClient(PLEX, "tok").refresh_section("1")
    assert len(responses.calls) == 1

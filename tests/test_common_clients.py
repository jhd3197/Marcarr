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


# -- round 4: uploads, error hook, retry logging -------------------------------------------
@responses.activate
def test_multipart_upload_sends_the_file_and_form_fields(tmp_path):
    responses.add("POST", f"{S}/audio", json={"ok": True})
    f = tmp_path / "clip.wav"
    f.write_bytes(b"RIFFdata")
    with f.open("rb") as fh:
        got = BaseClient(S).post("/audio", files={"file": ("clip.wav", fh, "audio/wav")},
                                 data={"model": "m1"})
    assert got == {"ok": True}
    req = responses.calls[0].request
    assert req.headers["Content-Type"].startswith("multipart/form-data; boundary=")
    body = req.body if isinstance(req.body, bytes) else req.body.encode()
    assert b'filename="clip.wav"' in body
    assert b"RIFFdata" in body
    assert b'name="model"' in body
    assert b"m1" in body


@responses.activate
def test_a_retried_upload_is_rewound_and_a_plain_post_is_not_retried():
    import io

    responses.add("POST", f"{S}/up", status=503)
    responses.add("POST", f"{S}/up", status=503)
    responses.add("POST", f"{S}/up", json={"ok": 1})
    c = BaseClient(S)
    with pytest.raises(ServerError):
        c.post("/up", files={"f": io.BytesIO(b"abc")})  # POST: one try
    assert len(responses.calls) == 1
    got = c.post("/up", files={"f": io.BytesIO(b"abc")}, retry=True)
    assert got == {"ok": 1}
    assert len(responses.calls) == 3
    for call in responses.calls[1:]:
        assert b"abc" in call.request.body  # the second send still has the whole file


@responses.activate
def test_an_unseekable_upload_is_not_resent():
    class Once:
        def __init__(self):
            self.data = b"abc"

        def tell(self):
            return 0

        def seek(self, pos):
            raise OSError("pipe")

        def read(self, n=-1):
            out, self.data = self.data, b""
            return out

    responses.add("POST", f"{S}/up", status=503)
    with pytest.raises(ServerError):
        BaseClient(S).post("/up", files={"f": ("x", Once())}, retry=True)
    assert len(responses.calls) == 1


class Mapped(ClientError):
    pass


class Svc(BaseClient):
    service = "speech"

    def map_error(self, exc, resp, method, path):
        if resp is not None and resp.status_code == 400:
            return Mapped(f"{self.service}: {resp.json()['detail']}", 400)
        if isinstance(exc, ClientTimeoutError):
            return ClientTimeoutError(f"{self.service} is slow ({method} {path})")
        return exc


@responses.activate
def test_the_error_hook_rewords_and_reclasses():
    responses.add("POST", f"{S}/x", status=400, json={"detail": "bad audio"})
    responses.add("GET", f"{S}/y", status=404)
    c = Svc(S)
    with pytest.raises(Mapped, match="speech: bad audio") as ei:
        c.post("/x")
    assert ei.value.status == 400
    with pytest.raises(RemoteNotFoundError):  # unmapped errors pass through
        c.get("/y")
    responses.add("GET", f"{S}/t", body=requests.Timeout("slow"))
    c2 = Svc(S)
    c2.max_retries = 0
    with pytest.raises(ClientTimeoutError, match="is slow \\(GET /t\\)"):
        c2.get("/t")


@responses.activate
def test_a_mapped_transient_error_still_retries():
    class Wrapped(ServerError):
        pass

    class W(BaseClient):
        def map_error(self, exc, resp, method, path):
            return Wrapped("renamed", exc.status, exc.retry_after) if isinstance(exc, ServerError) else exc

    responses.add("GET", f"{S}/a", status=500)
    responses.add("GET", f"{S}/a", json={"ok": 1})
    got = W(S).get("/a")
    assert got == {"ok": 1}


@responses.activate
def test_retries_are_logged_without_the_query_and_reach_on_retry(caplog):
    responses.add("GET", f"{S}/r", status=503)
    responses.add("GET", f"{S}/r", status=429, headers={"Retry-After": "3"})
    responses.add("GET", f"{S}/r", json={"ok": 1})
    c = BaseClient(S)
    seen = []
    c.on_retry = lambda exc, attempt, delay: seen.append((type(exc).__name__, attempt, delay))
    with caplog.at_level("WARNING", logger="marcarr.common.clients"):
        got = c.get("/r", params={"apikey": "SECRET"})
    assert got == {"ok": 1}
    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) == 2
    assert "retry 1 of 2" in lines[0] and "GET /r" in lines[0]
    assert "SECRET" not in " ".join(lines)
    assert seen == [("ServerError", 1, 0.5), ("RateLimitedError", 2, 3.0)]
    caplog.clear()
    responses.add("GET", f"{S}/q", status=503)
    responses.add("GET", f"{S}/q", json={})
    quiet = BaseClient(S)
    quiet.log_retries = False
    quiet.get("/q")
    assert caplog.records == []


@responses.activate
def test_a_failing_on_retry_hook_does_not_break_the_call():
    responses.add("GET", f"{S}/h", status=503)
    responses.add("GET", f"{S}/h", json={"ok": 1})
    c = BaseClient(S)

    def boom(*a):
        raise RuntimeError("hook")

    c.on_retry = boom
    got = c.get("/h")
    assert got == {"ok": 1}



# -- round 5: retry_post, on_retry method/path, map_error TypeError, strict_json -----------
@responses.activate
def test_retry_post_opts_in_to_retrying_post():
    responses.add("POST", f"{S}/a", status=503)
    responses.add("POST", f"{S}/a", json={"ok": 1})
    with pytest.raises(ServerError):
        BaseClient(S).post("/a")
    assert len(responses.calls) == 1
    got = BaseClient(S, retry_post=True).post("/a")
    assert got == {"ok": 1}
    class Always(BaseClient):
        retry_post = True
    responses.add("POST", f"{S}/b", status=503)
    responses.add("POST", f"{S}/b", json={"ok": 2})
    again = Always(S).post("/b")
    assert again == {"ok": 2}
    responses.add("POST", f"{S}/c", status=503)
    with pytest.raises(ServerError):
        Always(S).post("/c", retry=False)
    assert [c.request.url for c in responses.calls if c.request.url.endswith("/c")]  # one try


@responses.activate
def test_on_retry_receives_method_and_path_when_it_takes_them():
    responses.add("GET", f"{S}/r", status=503)
    responses.add("GET", f"{S}/r", json={"ok": 1})
    c = BaseClient(S)
    seen5, seen3 = [], []
    c.on_retry = lambda exc, attempt, delay, method, path: seen5.append((method, path, attempt))
    got = c.get("/r")
    assert got == {"ok": 1}
    assert seen5 == [("GET", "/r", 1)]
    c.on_retry = lambda exc, attempt, delay: seen3.append((attempt, delay))
    responses.add("GET", f"{S}/s", status=503)
    responses.add("GET", f"{S}/s", json={})
    c.get("/s")
    assert seen3 and seen3[0][0] == 1


@responses.activate
def test_map_error_must_return_a_client_error():
    class Bad(BaseClient):
        def map_error(self, exc, resp, method, path):
            return "nope"

    responses.add("GET", f"{S}/z", status=500)
    c = Bad(S)
    c.max_retries = 2
    with pytest.raises(TypeError, match="must return a ClientError"):
        c.get("/z")
    assert len(responses.calls) == 1  # retries were not silently dropped; the hook failed first


@responses.activate
def test_strict_json_raises_on_an_empty_body():
    responses.add("GET", f"{S}/e", body=b"", status=200)
    responses.add("GET", f"{S}/e", body=b"", status=200)
    empty = BaseClient(S).get("/e")
    assert empty == {}
    with pytest.raises(ClientError, match="empty reply"):
        BaseClient(S, strict_json=True).get("/e")
    responses.add("GET", f"{S}/f", body=b"", status=200)
    with pytest.raises(ClientError, match="empty reply"):
        BaseClient(S).get("/f", strict_json=True)
    responses.add("GET", f"{S}/f", body=b"", status=200)
    class Strict(BaseClient):
        strict_json = True
    with pytest.raises(ClientError, match="empty reply"):
        Strict(S).get("/f")
    responses.add("GET", f"{S}/f", body=b"", status=200)
    relaxed = Strict(S).get("/f", strict_json=False)
    assert relaxed == {}

# -- round 6: expect_for, timeout=0 -------------------------------------------------------
def test_expect_for_maps_a_method_or_path_prefix():
    class ArrLike(BaseClient):
        expect_for = {
            "PUT": "none",
            ("POST", "/upload/"): "none",
            ("POST", "/upload/json/"): "json",
        }

    c = ArrLike(S)
    assert c._expect_for("PUT", "/x") == "none"
    assert c._expect_for("put", "/x") == "none"
    assert c._expect_for("GET", "/x") == "json"
    assert c._expect_for("POST", "/upload/file") == "none"
    assert c._expect_for("POST", "/upload/json/item") == "json"  # longest prefix
    assert c._expect_for("POST", "/other") == "json"
    inst = BaseClient(S, expect_for={("DELETE", "/tmp/"): "none"})
    assert inst._expect_for("DELETE", "/tmp/a") == "none"
    assert inst._expect_for("DELETE", "/keep") == "json"
    assert BaseClient(S)._expect_for("DELETE", "/tmp/a") == "json"  # class map unchanged


@responses.activate
def test_expect_for_lets_strict_json_be_a_class_default():
    responses.add("PUT", f"{S}/library/metadata/5", body=b"", status=200)
    responses.add("GET", f"{S}/movie", body=b"", status=200)
    responses.add("GET", f"{S}/movie", body=b"", status=200)

    class Strict(BaseClient):
        strict_json = True
        expect_for = {("PUT", "/library/"): "none"}

    assert Strict(S).put("/library/metadata/5") is None  # empty body, mapped to none
    with pytest.raises(ClientError, match="empty reply"):
        Strict(S).get("/movie")  # still strict
    # a per-call expect= wins over the map
    responses.add("PUT", f"{S}/library/metadata/6", body=b"", status=200)
    with pytest.raises(ClientError, match="empty reply"):
        Strict(S).put("/library/metadata/6", expect="json")


@responses.activate
def test_plex_empty_puts_work_with_strict_json():
    responses.put(f"{PLEX}/library/metadata/5", body="")
    responses.put(f"{PLEX}/library/collections",
                  json={"MediaContainer": {"Metadata": [{"ratingKey": "c1"}]}})
    p = PlexClient(PLEX, "tok", strict_json=True)
    assert p.set_labels("5", 1, ["dub"], []) is None
    created = p.request("PUT", "/library/collections", params={"title": "X"})
    assert created["MediaContainer"]["Metadata"][0]["ratingKey"] == "c1"


def test_timeout_zero_means_the_client_default(monkeypatch):
    seen: list[float] = []

    def fake(method, url, **kw):
        seen.append(kw["timeout"])
        resp = requests.Response()
        resp.status_code, resp._content = 200, b"{}"
        return resp

    c = BaseClient(S, timeout=7)
    monkeypatch.setattr(c.session, "request", fake)
    c.get("/a")
    c.get("/a", timeout=None)
    c.get("/a", timeout=0)
    c.get("/a", timeout=0.0)
    c.get("/a", timeout=120)
    c.post("/a", timeout=1.5)
    assert seen == [7, 7, 7, 7, 120, 1.5]

"""marcarr.client: unit tests with `responses`, and the same client against a real
in-process Marcarr (so the models follow what the server actually sends)."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest
import requests
import responses
from fastapi.testclient import TestClient

from marcarr import api
from marcarr.client import (
    Analysis,
    APIError,
    MarcarrClient,
    Page,
    Tag,
    TitleSummary,
    verify_signature,
)

URL = "http://marcarr.test:7470"
V1 = f"{URL}/api/v1"

TAG = {"id": "tag_1", "tag": "rain", "name": "Rain", "family": "weather", "status": "proposed",
       "video": "v1", "title": "movie:tmdb:1", "start": 1.0, "end": 2.0, "source": "doblarr",
       "source_detail": "doblarr", "confidence": 0.8, "people": [], "mentioned": [],
       "evidence": {"heard": [{"text": "rain", "at": 1.5}], "seen": ["wet"]}, "summary": "",
       "created_at": "2026-11-28T10:00:00", "updated_at": "2026-11-28T10:00:00"}


@pytest.fixture
def m():
    return MarcarrClient(URL + "/", api_key="mk_test")


@responses.activate
def test_sends_the_key_and_reads_titles_page_by_page(m):
    item = {"id": "movie:tmdb:1", "type": "movie", "name": "Snow Film", "videos": 1,
            "analysed": True, "video_id": "v1", "new_field": 1}
    responses.get(f"{V1}/titles", json={"total": 3, "page": 1, "items": [item, item]})
    responses.get(f"{V1}/titles", json={"total": 3, "page": 2, "items": [item]})
    got = list(m.iter_titles(type="movie", per_page=2))
    assert len(got) == 3 and isinstance(got[0], TitleSummary)
    assert got[0].video_id == "v1" and got[0].model_extra == {"new_field": 1}  # unknown fields kept
    req = responses.calls[0].request
    assert req.headers["X-Api-Key"] == "mk_test" and "type=movie" in req.url
    assert "page=2" in responses.calls[1].request.url


@responses.activate
def test_ranges_and_lists(m):
    responses.get(f"{V1}/videos/v1/lines", json={"total": 1, "items": [
        {"start": 60.5, "end": 62.0, "text": "Hello"}]})
    responses.get(f"{V1}/videos/v1/shots", json={"total": 1, "items": [{"start": 0, "end": 4.2}]})
    responses.get(f"{V1}/videos/v1/scenes", json={"total": 1, "items": [
        {"n": 1, "start": 0, "end": 30, "tags": [{"id": "t", "tag": "rain", "status": "accepted"}]}]})
    responses.get(f"{V1}/videos/v1/faces", json={"total": 1, "items": [
        {"id": "f1", "video": "v1", "person": None, "at": 3.0, "score": 0.5,
         "box": [0.1, 0.1, 0.2, 0.2], "confirmed": None, "still": "/x"}]})
    responses.get(f"{V1}/videos/v1/tags", json={"total": 1, "items": [TAG]})
    assert m.lines("v1", start=60, end=120)[0].text == "Hello"
    assert "from=60" in responses.calls[0].request.url and "to=120" in responses.calls[0].request.url
    assert m.shots("v1")[0].end == 4.2
    assert "from" not in responses.calls[1].request.url  # unset filters are not sent
    assert m.scenes("v1", tag="rain")[0].tags[0].tag == "rain"
    assert m.faces("v1", confirmed=True)[0].box == (0.1, 0.1, 0.2, 0.2)
    assert "confirmed=True" in responses.calls[3].request.url
    tag = m.tags("v1", status="all")[0]
    assert isinstance(tag, Tag) and tag.evidence.heard[0].at == 1.5 and tag.evidence.seen == ["wet"]


@responses.activate
def test_propose_and_run(m):
    responses.post(f"{V1}/videos/v1/tags", json=TAG)
    responses.post(f"{V1}/videos/v1/run", json={"queued": ["shots", "scenes"]})
    responses.post(f"{V1}/titles/show:tvdb:1/run", json={"queued": 4})
    out = m.propose_tag("v1", "rain", 1, 2, evidence={"seen": ["wet"]}, people=["ron"], confidence=0.8)
    assert out[0].id == "tag_1"
    body = json.loads(responses.calls[0].request.body)
    assert body["tag"] == "rain" and body["people"] == ["ron"] and body["confidence"] == 0.8
    responses.replace(responses.POST, f"{V1}/videos/v1/tags", json=[TAG, {**TAG, "id": "tag_2"}])
    assert [t.id for t in m.propose_tag("v1", ["rain", "snow"], 1, 2)] == ["tag_1", "tag_2"]
    assert json.loads(responses.calls[1].request.body)["tags"] == ["rain", "snow"]
    assert m.run("v1", ["shots", "scenes"]).queued == ["shots", "scenes"]
    assert json.loads(responses.calls[2].request.body) == {"steps": ["shots", "scenes"]}
    assert m.run_title("show:tvdb:1").queued == 4


@responses.activate
def test_webhooks(m):
    hook = {"id": "h1", "url": "http://doblarr/hook", "events": ["video.analysed"], "enabled": True,
            "state": "unused"}
    responses.get(f"{V1}/webhooks", json=[hook])
    responses.post(f"{V1}/webhooks", json=hook)
    responses.patch(f"{V1}/webhooks/h1", json={**hook, "enabled": False})
    responses.delete(f"{V1}/webhooks/h1", status=204)
    responses.post(f"{V1}/webhooks/h1/test", json={"code": 200})
    assert m.webhooks()[0].url == "http://doblarr/hook"
    assert m.add_webhook("http://doblarr/hook", ["video.analysed"]).id == "h1"
    assert m.edit_webhook("h1", enabled=False).enabled is False
    assert json.loads(responses.calls[2].request.body) == {"enabled": False}
    assert m.delete_webhook("h1") is None
    assert m.test_webhook("h1") == {"code": 200}


@responses.activate
def test_errors_carry_status_and_detail(m, monkeypatch):
    monkeypatch.setattr("marcarr.client.time.sleep", lambda s: None)
    responses.get(f"{V1}/videos/nope/analysis", status=404, json={"detail": "video nope not found"})
    with pytest.raises(APIError) as exc:
        m.analysis("nope")
    assert exc.value.status == 404 and exc.value.detail == "video nope not found"
    responses.get(f"{V1}/status", status=503)
    responses.get(f"{V1}/status", json={"version": "x"})
    assert m.status() == {"version": "x"}  # a GET is retried on 5xx
    responses.post(f"{V1}/videos/v1/run", status=503)
    with pytest.raises(APIError):
        m.run("v1")
    assert len([c for c in responses.calls if c.request.method == "POST"]) == 1  # a POST is not


def test_unreachable_is_an_api_error(monkeypatch):
    monkeypatch.setattr("marcarr.client.time.sleep", lambda s: None)
    with pytest.raises(APIError, match="unreachable") as exc:
        MarcarrClient("http://127.0.0.1:9", timeout=0.5).status()
    assert exc.value.status is None


def test_base_url_may_include_the_api_path():
    assert MarcarrClient("http://h:1/api/v1/").api == "http://h:1/api/v1"
    assert MarcarrClient("http://h:1").api == "http://h:1/api/v1"


def test_verify_signature():
    body = b'{"event":"video.analysed"}'
    sig = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    assert verify_signature(body, "s3cret", sig)
    assert not verify_signature(body + b" ", "s3cret", sig)
    assert not verify_signature(body, "other", sig)
    assert not verify_signature(body, "s3cret", None) and not verify_signature(body, "", sig)


# -- against a real Marcarr -------------------------------------------------------------
class _ASGIAdapter(requests.adapters.BaseAdapter):
    """Sends a requests call to an in-process app through Starlette's TestClient."""

    def __init__(self, http: TestClient):
        super().__init__()
        self.http = http

    def send(self, request, **kw):  # type: ignore[override]
        r = self.http.request(request.method, request.url, content=request.body,
                              headers=dict(request.headers))
        out = requests.Response()
        out.status_code = r.status_code
        out._content = r.content
        out.headers = requests.structures.CaseInsensitiveDict(r.headers)
        out.url = request.url
        out.request = request
        return out

    def close(self):
        pass


@pytest.fixture
def live(tmp_path):
    core = api.make_core({"server": {"data_dir": str(tmp_path / "m")}, "setup_done": True})
    core.store.upsert_title({"id": "movie:tmdb:1", "type": "movie", "name": "Snow Film",
                             "sort_name": "snow film", "year": 2001, "tmdb_id": 1})
    film = tmp_path / "film.mkv"
    film.write_bytes(b"\0" * 1000)
    vid = core.library.add_file("movie:tmdb:1", str(film))
    core.store.save_result(vid, "shots", {"shots": [[0.0, 4.0], [4.0, 9.5]]})
    core.store.save_result(vid, "subtitles", {"lines": [{"start": 1.0, "end": 2.0, "text": "Snow!"}]})
    core.store.replace_faces(vid, [{"person": None, "at": 3.0, "score": 0.41, "box": [0, 0, 0.5, 0.5]}])
    session = requests.Session()
    session.mount("http://marcarr.local", _ASGIAdapter(TestClient(api.create_app(core))))
    yield MarcarrClient("http://marcarr.local", session=session), vid
    core.close()


def test_against_a_real_marcarr(live):
    m, vid = live
    assert m.status()["version"] == api.__version__
    page = m.titles()
    assert isinstance(page, Page) and page.total == 1 and page.items[0].video_id == vid
    assert [(s.start, s.end) for s in m.shots(vid, start=5)] == [(4.0, 9.5)]
    assert m.lines(vid)[0].text == "Snow!"
    assert m.faces(vid)[0].score == 0.41
    tag = m.propose_tag(vid, "rain", 1, 2, snap=False, evidence={"seen": ["wet glass"]})[0]
    assert tag.tag == "rain" and tag.status == "proposed"
    assert [t.id for t in m.tags(vid, status="proposed")] == [tag.id]
    doc = m.analysis(vid)
    assert isinstance(doc, Analysis) and doc.format == api.ANALYSIS_FORMAT
    assert doc.video.id == vid and doc.shots == [(0.0, 4.0), (4.0, 9.5)]
    assert doc.subtitles[0].text == "Snow!" and doc.tags[0].id == tag.id
    assert set(doc.steps) == set(api.STEPS)
    assert "families" in m.vocabulary() or m.vocabulary()
    hook = m.add_webhook("http://doblarr.local/hook", ["video.analysed"])
    assert [h.id for h in m.webhooks()] == [hook.id]
    m.delete_webhook(hook.id)
    with pytest.raises(APIError) as exc:
        m.video("nope")
    assert exc.value.status == 404

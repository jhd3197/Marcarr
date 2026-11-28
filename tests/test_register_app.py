"""register_app: the first call is retried with backoff, refusals are not, a timeout
reaches every call, and the handle reports each reply."""

from __future__ import annotations

import datetime as _dt
import threading

import pytest
import requests

import marcarr
from marcarr.client import APIError, AppHandle, MarcarrClient, Registration, register_app

REPLY = {"app": {"name": "doblarr"}, "modules": {}, "heartbeat_seconds": 21600}


class Flaky:
    """Stands in for MarcarrClient.register_app: fails with the given statuses first."""

    def __init__(self, *statuses: int | None, retry_after: str | None = None):
        self.statuses = list(statuses)
        self.retry_after = retry_after
        self.calls = 0
        self.timeout: float = 30

    def register_app(self, **manifest):
        self.calls += 1
        if self.statuses:
            st = self.statuses.pop(0)
            raise APIError(f"HTTP {st}", st, retry_after=self.retry_after)
        return Registration.model_validate({**REPLY, "app": {"name": manifest["name"]}})


@pytest.fixture
def slept(monkeypatch):
    out: list[float] = []
    monkeypatch.setattr("marcarr.client.time.sleep", out.append)
    return out


def test_version_is_a_release_or_the_next_dev_release():
    assert marcarr.__version__.startswith("0.3.")


def test_the_first_call_is_retried_with_backoff(slept):
    c = Flaky(None, 503, 429)
    app = register_app("doblarr", client=c, backoff=2, max_backoff=5)  # type: ignore[arg-type]
    assert app.reply.app.name == "doblarr" and c.calls == 4
    assert slept == [2, 4, 5]


def test_retry_after_is_honoured_up_to_the_cap(slept):
    c = Flaky(429, retry_after="30")
    register_app("doblarr", client=c, backoff=1, max_backoff=60)  # type: ignore[arg-type]
    assert slept == [30.0]


def test_it_gives_up_after_the_retries(slept):
    c = Flaky(503, 503, 503, 503, 503)
    with pytest.raises(APIError) as ei:
        register_app("doblarr", client=c, retries=2)  # type: ignore[arg-type]
    assert ei.value.status == 503 and c.calls == 3 and len(slept) == 2


def test_retries_none_keeps_going(slept):
    c = Flaky(*([None] * 12))
    app = register_app("doblarr", client=c, retries=None, max_backoff=300)  # type: ignore[arg-type]
    assert c.calls == 13 and max(slept) == 300 and app.reply.app.name == "doblarr"


@pytest.mark.parametrize("status", [400, 401, 403, 409])
def test_refusals_are_raised_at_once(slept, status):
    c = Flaky(status)
    with pytest.raises(APIError):
        register_app("doblarr", client=c)  # type: ignore[arg-type]
    assert c.calls == 1 and slept == []


def test_chosen_refusals_can_be_retried(slept):
    c = Flaky(409, 403)
    register_app("doblarr", client=c, retry_statuses={403, 409})  # type: ignore[arg-type]
    assert c.calls == 3


def test_timeout_reaches_requests(monkeypatch, slept):
    seen: list[float] = []

    def fake(self, method, url, **kw):
        seen.append(kw.get("timeout"))
        raise requests.ConnectTimeout("slow")

    monkeypatch.setattr(requests.Session, "request", fake)
    with pytest.raises(APIError):
        register_app("doblarr", url="http://marcarr.test:7470", timeout=4, retries=1)
    assert seen == [4, 4]
    c = MarcarrClient("http://marcarr.test:7470")
    with pytest.raises(APIError):
        register_app("doblarr", client=c, timeout=2.5, retries=0)
    assert c.timeout == 2.5 and seen[-1] == 2.5


def test_last_heartbeat_and_on_reply(slept):
    c = Flaky()
    replies: list[Registration] = []
    got3 = threading.Event()

    def hook(r):
        replies.append(r)
        if len(replies) >= 3:
            got3.set()

    before = _dt.datetime.now(_dt.UTC)
    app = register_app("doblarr", client=c, heartbeat=True, interval=0.02,  # type: ignore[arg-type]
                       on_reply=hook)
    try:
        assert got3.wait(5)
    finally:
        app.stop()
    assert app.last_heartbeat >= before and app.last_heartbeat.tzinfo is not None
    assert all(r.app.name == "doblarr" for r in replies)


def test_a_failing_on_reply_does_not_stop_the_heartbeat(slept):
    c = Flaky()
    calls = []

    def boom(r):
        calls.append(r)
        raise RuntimeError("app bug")

    app = AppHandle(c, {"name": "doblarr"}, c.register_app(name="doblarr"), None,  # type: ignore[arg-type]
                    on_reply=boom)
    first = app.last_heartbeat
    reply = app.beat()
    assert reply.app.name == "doblarr" and len(calls) == 2 and app.last_heartbeat >= first
    app.on_reply = None
    app.beat()
    assert len(calls) == 2

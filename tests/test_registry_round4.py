"""Registry round 4 (Doblarr's 0.3.0 adoption): register_app can be stopped, reports each
failed attempt, keeps retrying a not-JSON or 404 reply when it has no retry limit, hands
its handle to on_reply, falls back to registering without a refused callback, and
modules.changed can carry the backfill progress."""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import Future

import pytest
import responses

from marcarr.client import (
    APIError,
    AppHandle,
    MarcarrClient,
    Registration,
    RegistrationStopped,
    register_app,
)

REPLY = {"app": {"name": "doblarr"}, "modules": {}, "heartbeat_seconds": 21600}
HOOK = "http://127.0.0.1:6464/hooks/marcarr"


class Script:
    """Stands in for MarcarrClient.register_app: raises the queued errors, then answers."""

    def __init__(self, *errors: APIError | None):
        self.errors = list(errors)
        self.timeout: float = 30
        self.sent: list[dict] = []

    def register_app(self, **manifest):
        self.sent.append(manifest)
        if self.errors:
            err = self.errors.pop(0)
            if err is not None:
                raise err
        return Registration.model_validate({**REPLY, "app": {"name": manifest["name"]}})


def E(status: int | None, detail: str = "", retry_after: str | None = None) -> APIError:
    return APIError(f"HTTP {status}", status, detail, retry_after)


@pytest.fixture
def slept(monkeypatch):
    out: list[float] = []
    monkeypatch.setattr("marcarr.client.time.sleep", out.append)
    return out


# -- 1. stop -----------------------------------------------------------------------------
def test_stop_ends_the_backoff_wait_at_once():
    stop = threading.Event()
    c = Script(*[E(503)] * 50)
    result: list[BaseException] = []

    def run():
        try:
            register_app("doblarr", client=c, retries=None, backoff=30, max_backoff=60,  # type: ignore[arg-type]
                         stop=stop)
        except BaseException as exc:  # noqa: BLE001
            result.append(exc)

    t = threading.Thread(target=run)
    t.start()
    deadline = time.monotonic() + 5
    while not c.sent and time.monotonic() < deadline:
        time.sleep(0.01)
    started = time.monotonic()
    stop.set()
    t.join(5)
    assert not t.is_alive() and time.monotonic() - started < 2  # not the 30 s backoff
    assert isinstance(result[0], RegistrationStopped) and result[0].status is None
    assert len(c.sent) == 1


def test_a_stop_set_beforehand_makes_no_call():
    stop = threading.Event()
    stop.set()
    c = Script()
    with pytest.raises(RegistrationStopped):
        register_app("doblarr", client=c, stop=stop)  # type: ignore[arg-type]
    assert c.sent == []


def test_the_stop_event_also_stops_the_heartbeat_and_handle_stop_sets_it():
    stop = threading.Event()
    c = Script()
    app = register_app("doblarr", client=c, heartbeat=True, interval=0.01, stop=stop)  # type: ignore[arg-type]
    assert app.thread is not None and not app.stopped
    stop.set()
    app.thread.join(5)
    assert not app.thread.is_alive() and app.stopped
    other = threading.Event()
    app2 = register_app("doblarr", client=c, heartbeat=True, interval=60, stop=other)  # type: ignore[arg-type]
    app2.stop()
    assert other.is_set()


def test_without_a_stop_event_nothing_changes(slept):
    c = Script(E(503))
    register_app("doblarr", client=c, backoff=2)  # type: ignore[arg-type]
    assert slept == [2]


# -- 2. on_attempt_failed ------------------------------------------------------------------
def test_on_attempt_failed_sees_each_failure_and_the_next_delay(slept):
    seen: list[tuple[int, int | None, float | None]] = []
    c = Script(E(503), E(None), E(429, retry_after="9"))
    register_app("doblarr", client=c, backoff=1, max_backoff=60,  # type: ignore[arg-type]
                 on_attempt_failed=lambda n, err, d: seen.append((n, err.status, d)))
    assert seen == [(1, 503, 1.0), (2, None, 2.0), (3, 429, 9.0)]


def test_on_attempt_failed_is_told_when_it_gives_up_and_a_bad_hook_is_ignored(slept):
    seen = []

    def hook(n, err, d):
        seen.append((n, err.status, d))
        raise RuntimeError("app bug")

    with pytest.raises(APIError) as ei:
        register_app("doblarr", client=Script(E(401)), on_attempt_failed=hook)  # type: ignore[arg-type]
    assert ei.value.status == 401 and seen == [(1, 401, None)]
    seen.clear()
    with pytest.raises(APIError):
        register_app("doblarr", client=Script(E(503), E(503), E(503)), retries=2,  # type: ignore[arg-type]
                     on_attempt_failed=hook)
    assert seen[-1] == (3, 503, None) and len(seen) == 3


# -- 3. retries=None keeps trying a not-JSON 200 and a 404 ----------------------------------
def test_with_no_retry_limit_a_non_json_reply_and_a_404_are_retried(slept):
    c = Script(E(200), E(404), E(200), E(404))
    app = register_app("doblarr", client=c, retries=None, backoff=1)  # type: ignore[arg-type]
    assert app.reply.app.name == "doblarr" and len(c.sent) == 5
    assert slept == [1, 2, 4, 8]


def test_with_a_limit_they_still_fail_at_once(slept):
    for status in (200, 404):
        with pytest.raises(APIError) as ei:
            register_app("doblarr", client=Script(E(status)), retries=3)  # type: ignore[arg-type]
        assert ei.value.status == status
    assert slept == []


def test_a_refusal_is_still_final_without_a_limit(slept):
    for status in (401, 403, 409):
        with pytest.raises(APIError):
            register_app("doblarr", client=Script(E(status)), retries=None)  # type: ignore[arg-type]


@responses.activate
def test_a_200_that_is_not_marcarrs_reply_is_an_api_error_and_retried_when_unlimited(slept):
    url = "http://marcarr.test/api/v1/apps/register"
    responses.add("POST", url, body="<html>login</html>", status=200)
    responses.add("POST", url, json={"unrelated": True}, status=200)
    responses.add("POST", url, json=REPLY, status=200)
    c = MarcarrClient("http://marcarr.test", max_retries=0)
    app = register_app("doblarr", client=c, retries=None, backoff=1)
    assert app.reply.app.name == "doblarr" and len(responses.calls) == 3


# -- 4. on_reply and the handle ---------------------------------------------------------------
def test_on_reply_gets_the_handle_when_it_takes_two_arguments():
    got: list[tuple[Registration, AppHandle]] = []
    app = register_app("doblarr", client=Script(),  # type: ignore[arg-type]
                       on_reply=lambda reply, handle: got.append((reply, handle)))
    assert len(got) == 1 and got[0][1] is app and got[0][0] is app.reply
    assert app.last_heartbeat is not None


def test_the_first_on_reply_sees_a_whole_handle():
    seen: dict = {}

    def hook(reply, handle):
        seen["thread"] = handle.thread
        seen["fallback"] = handle.fallback
        seen["beat"] = handle.last_heartbeat

    app = register_app("doblarr", client=Script(), heartbeat=True, interval=60, on_reply=hook)  # type: ignore[arg-type]
    try:
        assert seen["thread"] is app.thread and app.thread is not None
        assert seen["fallback"] == "" and seen["beat"] is not None
    finally:
        app.stop()


def test_one_argument_callbacks_and_ones_with_a_default_get_the_reply_alone():
    calls: list[tuple] = []

    def one(reply):
        calls.append((reply,))

    def defaulted(reply, extra="x"):
        calls.append((reply, extra))

    class Obj:
        def method(self, reply):
            calls.append((reply, "m"))

    for hook in (one, defaulted, Obj().method, lambda r: calls.append((r,))):
        calls.clear()
        register_app("doblarr", client=Script(), on_reply=hook)  # type: ignore[arg-type]
        assert len(calls) == 1 and isinstance(calls[0][0], Registration)
        assert calls[0][1:] in ((), ("x",), ("m",))


def test_a_second_parameter_called_handle_is_given_even_with_a_default():
    got = []

    def hook(reply, handle=None):
        got.append(handle)

    app = register_app("doblarr", client=Script(), on_reply=hook)  # type: ignore[arg-type]
    assert got == [app]


# -- 5. fallback ------------------------------------------------------------------------------
def test_a_refused_callback_falls_back_to_registering_without_it(slept, caplog):
    seen = []
    c = Script(E(400, "manifest webhook_url: blocked address"))
    with caplog.at_level("WARNING", logger="marcarr.client"):
        app = register_app("doblarr", client=c, base_url="auto", port=8080,  # type: ignore[arg-type]
                           webhook_url="/hooks/marcarr", heartbeat=True, interval=60,
                           on_attempt_failed=lambda n, e, d: seen.append((n, e.status, d)))
    try:
        assert len(c.sent) == 2
        assert c.sent[0]["webhook_url"] == "/hooks/marcarr" and c.sent[0]["base_url"] == "auto"
        assert c.sent[1]["webhook_url"] == "" and c.sent[1]["base_url"] == ""
        assert app.dropped == ("base_url", "webhook_url")
        assert "blocked address" in app.fallback and "without them" in app.fallback
        assert app.manifest["webhook_url"] == ""  # the heartbeat stays without it
        assert any("blocked address" in r.getMessage() for r in caplog.records)
        assert seen == [(1, 400, 0.0)] and slept == []
    finally:
        app.stop()


def test_an_explicit_base_url_is_kept_and_only_the_webhook_dropped():
    c = Script(E(422))
    app = register_app("doblarr", client=c, base_url="http://10.0.0.5:80",  # type: ignore[arg-type]
                       webhook_url="http://10.0.0.5:80/h")
    assert c.sent[1]["base_url"] == "http://10.0.0.5:80" and c.sent[1]["webhook_url"] == ""
    assert app.dropped == ("webhook_url",) and "without it" in app.fallback


def test_the_fallback_can_be_turned_off_and_does_not_apply_without_a_callback():
    with pytest.raises(APIError) as ei:
        register_app("doblarr", client=Script(E(400)), webhook_url="/h", fallback=False)  # type: ignore[arg-type]
    assert ei.value.status == 400
    c = Script(E(400))
    with pytest.raises(APIError):  # a bad manifest with nothing to drop is still an error
        register_app("doblarr", client=c, needs=["nope"])  # type: ignore[arg-type]
    assert len(c.sent) == 1


def test_if_the_fallback_is_refused_too_that_error_is_raised():
    c = Script(E(400, "callback"), E(400, "name is bad"))
    with pytest.raises(APIError, match="400") as ei:
        register_app("doblarr", client=c, webhook_url="/h")  # type: ignore[arg-type]
    assert ei.value.detail == "name is bad" and len(c.sent) == 2


def test_a_real_server_refusing_the_webhook_address(client, core):
    m = MarcarrClient("http://testserver", session=client, max_retries=0)
    app = register_app("doblarr", ["scenes"], client=m, webhook_url="http://169.254.169.254/h")
    assert app.dropped == ("webhook_url",) and "metadata" in app.fallback.lower()
    assert app.reply.webhook_secret and app.reply.app.webhook_url == ""


# -- 6. progress in modules.changed -------------------------------------------------------------
@pytest.fixture()
def sync_pool(core, monkeypatch):
    class Now:
        def submit(self, fn, *a, **kw):
            f: Future = Future()
            f.set_result(fn(*a, **kw))
            return f

    monkeypatch.setattr(core.events, "pool", Now())


def _steps(core, **steps: bool) -> None:
    new = core.cfg.model_copy(deep=True)
    new.analysis = type(new.analysis).model_validate(
        {**new.analysis.model_dump(), "steps": {**core.cfg.analysis.steps, **steps}})
    core.save_config(new)


@responses.activate
def test_progress_is_in_the_push_only_for_apps_that_ask(client, core, sync_pool) -> None:
    responses.add(responses.POST, HOOK, status=204)
    m = MarcarrClient("http://testserver", session=client, max_retries=0)
    reply = m.register_app("asks", ["shots", "scenes"], webhook_url=HOOK, webhook_progress=True)
    m.register_app("plain", ["shots", "scenes"], webhook_url=HOOK)
    assert reply.app.webhook_progress is True
    _steps(core, scenes=False)
    bodies = {json.loads(c.request.body)["app"]: json.loads(c.request.body)
              for c in responses.calls}
    assert set(bodies) == {"asks", "plain"}
    prog = bodies["asks"]["progress"]
    assert set(prog) >= {"needs", "total", "done", "left", "percent"}
    assert "progress" not in bodies["plain"]
    # the same state again sends nothing, progress or not
    n = len(responses.calls)
    core.modules.notify_apps()
    assert len(responses.calls) == n


@responses.activate
def test_asking_for_progress_can_be_turned_off_by_registering_again(client, core, sync_pool) -> None:
    responses.add(responses.POST, HOOK, status=204)
    m = MarcarrClient("http://testserver", session=client, max_retries=0)
    m.register_app("doblarr", ["scenes"], webhook_url=HOOK, webhook_progress=True)
    again = m.register_app("doblarr", ["scenes"], webhook_url=HOOK)
    assert again.app.webhook_progress is False
    _steps(core, scenes=False)
    assert "progress" not in json.loads(responses.calls[0].request.body)

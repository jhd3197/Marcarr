"""Registry round 5: on_attempt_failed covers heartbeats, beat() sets last_error,
and a fallback of base_url=auto does not re-send port."""

from __future__ import annotations

import threading
import time

import pytest

from marcarr.client import APIError, Registration, register_app

REPLY = {"app": {"name": "doblarr"}, "modules": {}, "heartbeat_seconds": 21600}


class Script:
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


def test_fallback_drops_port_along_with_auto_base_url():
    c = Script(E(400, "manifest base_url: blocked address"))
    app = register_app("doblarr", client=c, base_url="auto", port=8080,  # type: ignore[arg-type]
                       webhook_url="/hooks/marcarr")
    assert len(c.sent) == 2
    assert c.sent[0]["base_url"] == "auto" and c.sent[0]["port"] == 8080
    assert c.sent[1]["base_url"] == "" and c.sent[1]["webhook_url"] == ""
    assert "port" not in c.sent[1]
    assert app.dropped == ("base_url", "webhook_url")


def test_an_explicit_base_url_keeps_port_when_only_the_webhook_is_dropped():
    c = Script(E(422))
    register_app("doblarr", client=c, base_url="http://10.0.0.5:80", port=80,  # type: ignore[arg-type]
                 webhook_url="http://10.0.0.5:80/h")
    assert c.sent[1]["base_url"] == "http://10.0.0.5:80" and c.sent[1].get("port") == 80
    assert c.sent[1]["webhook_url"] == ""


def test_beat_sets_last_error_and_clears_it_on_success():
    seen: list[tuple[int, int | None, float | None]] = []
    c = Script()
    app = register_app(
        "doblarr", client=c,  # type: ignore[arg-type]
        on_attempt_failed=lambda n, err, d: seen.append((n, err.status, d)),  # type: ignore[union-attr]
    )
    assert app.last_error is None
    c.errors.append(E(503))
    with pytest.raises(APIError) as ei:
        app.beat()
    assert ei.value.status == 503
    assert app.last_error is ei.value and seen == [(1, 503, None)]
    c.errors.append(E(429))
    with pytest.raises(APIError):
        app.beat()
    assert seen[-1] == (2, 429, None) and app.last_error is not None
    app.beat()
    assert app.last_error is None
    c.errors.append(E(503))
    with pytest.raises(APIError):
        app.beat()
    assert seen[-1] == (1, 503, None)  # the count restarts after a success


def test_the_heartbeat_thread_reports_failures_with_the_next_delay():
    seen: list[tuple[int, int | None, float | None]] = []
    got = threading.Event()

    def hook(n, err, d):
        seen.append((n, err.status, d))
        if len(seen) >= 2:
            got.set()

    c = Script()
    app = register_app("doblarr", client=c, heartbeat=True, interval=0.05,  # type: ignore[arg-type]
                       on_attempt_failed=hook)
    c.errors.extend([E(503), E(503)])
    try:
        assert got.wait(5)
        assert seen[0] == (1, 503, 0.05)
        assert seen[1] == (2, 503, 0.05)
        assert app.last_error is not None and app.last_error.status == 503  # type: ignore[union-attr]
        time.sleep(0.01)
    finally:
        app.stop()

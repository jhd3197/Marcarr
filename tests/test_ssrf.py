"""Outgoing URLs (urlguard) and signed, replay-safe webhooks."""

from __future__ import annotations

import hashlib
import hmac
import time

import pytest
import responses
from fastapi.testclient import TestClient

from marcarr.client import verify_signature, verify_webhook
from marcarr.common import urlguard
from marcarr.common.urlguard import UnsafeURL, check_url
from marcarr.core import Core


@pytest.mark.parametrize("url", [
    "http://169.254.169.254/latest/meta-data/", "http://[fe80::1]/", "http://169.254.1.1:8080",
    "http://metadata.google.internal/computeMetadata/v1/", "http://100.100.100.200/",
    "http://[fd00:ec2::254]/", "http://0.0.0.0:7470/", "http://[::ffff:169.254.169.254]/",
    "http://224.0.0.1/", "ftp://example.com/", "file:///etc/passwd", "http://user:pw@host/", "http:///x",
])
def test_refused(url: str) -> None:
    with pytest.raises(UnsafeURL):
        check_url(url)


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:6464/api/webhooks/marcarr", "http://localhost:6464/x", "http://192.168.1.5:32400",
    "http://10.0.0.2/", "http://fanscut:6464/hook", "https://hooks.example.com/x", "http://[::1]:8080/",
])
def test_allowed(url: str) -> None:
    assert check_url(url) == url


def test_resolved_names_are_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    import ipaddress

    monkeypatch.setattr(urlguard, "resolve", lambda host, port=None: [ipaddress.ip_address("169.254.169.254")])
    assert check_url("http://sneaky.example/")  # as written it is fine
    with pytest.raises(UnsafeURL, match="sneaky.example"):
        check_url("http://sneaky.example/", resolve_host=True)


def test_allow_list(monkeypatch: pytest.MonkeyPatch) -> None:
    assert check_url("http://169.254.10.10/", allow=["169.254.0.0/16"])
    assert check_url("http://metadata.google.internal/", allow=["metadata.google.internal"])
    monkeypatch.setenv("MARCARR_OUTBOUND_ALLOW", "169.254.10.10")
    assert check_url("http://169.254.10.10/")


def test_webhook_to_metadata_is_refused(client: TestClient) -> None:
    r = client.post("/api/v1/webhooks", json={"url": "http://169.254.169.254/x", "events": []})
    assert r.status_code == 400
    assert "link-local" in r.json()["detail"] or "metadata" in r.json()["detail"]
    ok = client.post("/api/v1/webhooks", json={"url": "http://127.0.0.1:9/x", "events": []}).json()
    r = client.patch(f"/api/v1/webhooks/{ok['id']}", json={"url": "http://metadata.google.internal/"})
    assert r.status_code == 400


def test_plex_and_ai_addresses_are_checked(client: TestClient) -> None:
    r = client.put("/api/v1/settings", json={"plex": {"url": "http://169.254.169.254/", "token": "t" * 12}})
    assert r.status_code == 400
    r = client.put("/api/v1/settings", json={"ai": {"base_url": "http://169.254.169.254/v1"}})
    assert r.status_code == 400
    r = client.post("/api/v1/settings/plex/test", json={"url": "http://169.254.169.254/", "token": "t" * 12})
    assert r.json()["ok"] is False and "metadata" in r.json()["error"]


def test_outbound_allow_is_config_only(client: TestClient) -> None:
    assert client.put("/api/v1/settings", json={"server": {"outbound_allow": ["0.0.0.0/0"]}}).status_code == 400


@responses.activate
def test_webhook_secret_shown_once_and_calls_signed(client: TestClient, core: Core) -> None:
    responses.add(responses.POST, "http://127.0.0.1:6464/hook", status=200)
    h = client.post("/api/v1/webhooks", json={"url": "http://127.0.0.1:6464/hook",
                                              "events": ["step.finished"]}).json()
    secret = h["secret"]
    assert len(secret) >= 32
    assert all("secret" not in x for x in client.get("/api/v1/webhooks").json())

    call = client.post(f"/api/v1/webhooks/{h['id']}/test").json()
    assert call["code"] == 200
    req = responses.calls[0].request
    body = req.body if isinstance(req.body, bytes) else req.body.encode()
    assert verify_webhook(body, secret, req.headers)
    assert verify_signature(body, secret, req.headers["X-Marcarr-Signature"])
    assert req.headers["X-Marcarr-Delivery"] == call["id"]
    ts = int(req.headers["X-Marcarr-Timestamp"])
    assert abs(ts - time.time()) < 60
    want = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert req.headers["X-Marcarr-Signature-V2"] == f"sha256={want}"
    # replayed later, or with another body: refused
    assert not verify_webhook(body, secret, req.headers, now=ts + 3600)
    assert not verify_webhook(body + b" ", secret, req.headers)

    renewed = client.post(f"/api/v1/webhooks/{h['id']}/secret").json()["secret"]
    assert renewed != secret
    assert not verify_webhook(body, renewed, req.headers)


@responses.activate
def test_webhook_redirects_are_not_followed(client: TestClient) -> None:
    responses.add(responses.POST, "http://127.0.0.1:6464/hook", status=302,
                  headers={"Location": "http://169.254.169.254/"})
    h = client.post("/api/v1/webhooks", json={"url": "http://127.0.0.1:6464/hook", "events": []}).json()
    call = client.post(f"/api/v1/webhooks/{h['id']}/test").json()
    assert call["code"] == 302 and "redirect" in call["error"]
    assert len(responses.calls) == 1


def test_webhook_send_rechecks_the_address(client: TestClient, core: Core, monkeypatch: pytest.MonkeyPatch) -> None:
    import ipaddress

    h = client.post("/api/v1/webhooks", json={"url": "http://rebinds.example/hook", "events": []}).json()
    monkeypatch.setattr(urlguard, "resolve", lambda host, port=None: [ipaddress.ip_address("169.254.169.254")])
    call = client.post(f"/api/v1/webhooks/{h['id']}/test").json()
    assert call["code"] is None and "metadata" in call["error"]


def test_scheme_is_still_required(client: TestClient) -> None:
    r = client.post("/api/v1/webhooks", json={"url": "ftp://x/", "events": []})
    assert r.status_code == 400

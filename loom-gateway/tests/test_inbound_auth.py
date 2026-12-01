"""Inbound authentication: service token or signed agent Session_Token, nothing else."""
import base64
import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient

from config import settings
from conftest import AUTH, SERVICE_TOKEN
from main import app
from security.inbound import session_secret

BASE = "test-signing-base-0123456789"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _jwt(claims: dict, base: str = BASE, alg: str = "HS256") -> str:
    head = _b64(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    body = _b64(json.dumps(claims).encode())
    sig = hmac.new(session_secret(base).encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64(sig)}"


def _claims(**over) -> dict:
    return {"agent_id": "a1", "project_id": "p1", "attempt_id": "t1", "jti": "j1",
            "exp": int(time.time()) + 60, "purpose": "agent-session", **over}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(settings, "signing_key", BASE)
    return TestClient(app)


def _get(client: TestClient, token: str | None):
    headers = {} if token is None else {"Authorization": f"Bearer {token}"}
    return client.get("/v1/models", headers=headers)


def test_health_is_the_only_public_route(client: TestClient) -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/v1/models").status_code == 401
    assert client.get("/v1/models", headers=AUTH).status_code == 200


def test_valid_session_token_is_accepted(client: TestClient) -> None:
    assert _get(client, _jwt(_claims())).status_code == 200


@pytest.mark.parametrize("token", [
    "", "not-a-token", SERVICE_TOKEN + "x",
    _jwt(_claims(exp=1)),
    _jwt(_claims(), base="another-signing-base-0123456789"),
    _jwt(_claims(purpose="other")),
    _jwt(_claims(), alg="none"),
])
def test_bad_tokens_are_rejected(client: TestClient, token: str) -> None:
    reply = _get(client, token)
    assert reply.status_code == 401 and reply.json()["error"]["code"] == "unauthorized"


def test_without_a_signing_key_only_the_service_token_works(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "signing_key", "")
    open_client = TestClient(app)
    assert _get(open_client, _jwt(_claims())).status_code == 401
    assert _get(open_client, SERVICE_TOKEN).status_code == 200


def test_without_any_secret_every_call_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "signing_key", "")
    monkeypatch.setattr(settings, "gateway_token", "")
    assert _get(TestClient(app), "anything").status_code == 401


def test_metrics_are_authenticated_and_every_reply_carries_a_traceparent(client: TestClient) -> None:
    parent = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
    refused = client.get("/metrics", headers={"traceparent": parent})
    assert refused.status_code == 401 and refused.headers["traceparent"].split("-")[1] == parent.split("-")[1]
    served = client.get("/metrics", headers=AUTH)
    assert served.status_code == 200 and "loom_http_requests_total" in served.text

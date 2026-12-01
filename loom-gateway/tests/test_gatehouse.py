"""Unit tests for the 7-step fail-closed Gatehouse proxy and Broker screening."""
from __future__ import annotations

import base64
import json

import httpx
import pytest

import broker as broker_module
from broker import Broker, CallContext
from config import Settings
from gatehouse.caller import GatehouseDenied, sign_session_token, verify_caller
from gatehouse.proxy import (
    AuditRecord,
    GatehouseAuditError,
    GatehouseBlocked,
    GatehouseProxy,
    GatehouseRequest,
    strip_redirect_credentials,
)
from gatehouse.screening import SecretEchoDetected, screen_response_body
from providers.contracts import CompletionRequest, Message
from registry import ROLE_ORCHESTRATOR, build_registry, role_routes
from router import ModelRouter
from test_broker import FakeApi
from test_router import Fake

SIGNING_KEY = "test-gatehouse-signing-key-0123456789"
FAKE_SECRET = "sk-testfake" + "A" * 20
FAKE_NVAPI = "nvapi-testfake" + "B" * 20


def _token(project_id: str = "proj-1", exp: float | None = None) -> str:
    payload: dict[str, object] = {"sub": "agent-1", "agent_id": "agent-1", "project_id": project_id}
    if exp is not None:
        payload["exp"] = exp
    return sign_session_token(payload, SIGNING_KEY)


def test_caller_verification_rejects_external_origin_and_bad_token() -> None:
    token = _token()
    with pytest.raises(GatehouseDenied, match="origin"):
        verify_caller(source_ip="8.8.8.8", session_token=token, signing_key=SIGNING_KEY)
    with pytest.raises(GatehouseDenied, match="signature"):
        verify_caller(source_ip="172.18.0.5", session_token=token + "tamper", signing_key=SIGNING_KEY)
    expired = _token(exp=100.0)
    with pytest.raises(GatehouseDenied, match="expired"):
        verify_caller(source_ip="127.0.0.1", session_token=expired, signing_key=SIGNING_KEY, now=200.0)
    caller = verify_caller(source_ip="172.18.0.5", session_token=token, signing_key=SIGNING_KEY, expected_project_id="proj-1")
    assert caller.subject == "agent-1" and caller.project_id == "proj-1"


def test_allowlist_rejects_unreviewed_host_scheme_path_and_method() -> None:
    dispatched: list[httpx.Request] = []
    client = httpx.Client(transport=httpx.MockTransport(lambda req: dispatched.append(req) or httpx.Response(200)))
    proxy = GatehouseProxy(
        signing_key=SIGNING_KEY,
        secret_resolver=lambda _p, _proj: FAKE_SECRET,
        http_client=client,
    )
    bad_requests = [
        GatehouseRequest("openai", "POST", "https://evil.example.com/v1/chat/completions",
                         source_ip="127.0.0.1", session_token=_token()),
        GatehouseRequest("openai", "POST", "http://api.openai.com/v1/chat/completions",
                         source_ip="127.0.0.1", session_token=_token()),
        GatehouseRequest("openai", "POST", "https://api.openai.com/admin/keys",
                         source_ip="127.0.0.1", session_token=_token()),
        GatehouseRequest("openai", "DELETE", "https://api.openai.com/v1/chat/completions",
                         source_ip="127.0.0.1", session_token=_token()),
    ]
    for req in bad_requests:
        with pytest.raises(GatehouseBlocked):
            proxy.forward(req)
    assert dispatched == []


def test_placeholder_swap_and_prelog_audit_hook_fail_closed() -> None:
    seen_headers: list[dict[str, str]] = []
    audits: list[AuditRecord] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(req.headers))
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))

    def failing_hook(_rec: AuditRecord) -> None:
        raise RuntimeError("audit sink down")

    failing_proxy = GatehouseProxy(
        signing_key=SIGNING_KEY,
        secret_resolver=lambda _p, _proj: FAKE_SECRET,
        http_client=client,
        audit_hook=failing_hook,
    )
    req = GatehouseRequest(
        "openai",
        "POST",
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": "Bearer loom-placeholder-token", "x-api-key": "placeholder"},
        source_ip="10.0.0.4",
        session_token=_token(),
    )
    with pytest.raises(GatehouseAuditError):
        failing_proxy.forward(req)
    assert seen_headers == []

    ok_proxy = GatehouseProxy(
        signing_key=SIGNING_KEY,
        secret_resolver=lambda _p, _proj: FAKE_SECRET,
        http_client=client,
        audit_hook=audits.append,
    )
    resp = ok_proxy.forward(req)
    assert resp.status_code == 200
    assert seen_headers[0]["authorization"] == f"Bearer {FAKE_SECRET}"
    assert "x-api-key" not in seen_headers[0]
    assert audits[0].caller_subject == "agent-1"


def test_redirect_credential_stripping_and_disallowed_redirect_block() -> None:
    requests_seen: list[tuple[str, dict[str, str]]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        requests_seen.append((str(req.url), dict(req.headers)))
        if req.url.path == "/v1/chat/completions":
            return httpx.Response(302, headers={"Location": "https://api.openai.com/v1/responses"})
        return httpx.Response(200, text="ok")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    no_redirect_proxy = GatehouseProxy(
        signing_key=SIGNING_KEY,
        secret_resolver=lambda _p, _proj: FAKE_SECRET,
        http_client=client,
        audit_hook=lambda _r: None,
        follow_redirects=False,
    )
    req = GatehouseRequest(
        "openai",
        "POST",
        "https://api.openai.com/v1/chat/completions",
        source_ip="127.0.0.1",
        session_token=_token(),
    )
    resp_302 = no_redirect_proxy.forward(req)
    assert resp_302.status_code == 302
    assert len(requests_seen) == 1

    requests_seen.clear()
    strip_proxy = GatehouseProxy(
        signing_key=SIGNING_KEY,
        secret_resolver=lambda _p, _proj: FAKE_SECRET,
        http_client=client,
        audit_hook=lambda _r: None,
        follow_redirects=True,
    )
    resp_200 = strip_proxy.forward(req)
    assert resp_200.status_code == 200
    assert len(requests_seen) == 2
    assert "authorization" in requests_seen[0][1]
    assert "authorization" not in requests_seen[1][1]
    assert "x-api-key" not in strip_redirect_credentials({"x-api-key": "k", "content-type": "application/json"})

    def evil_redirect_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example.com/steal"})

    evil_proxy = GatehouseProxy(
        signing_key=SIGNING_KEY,
        secret_resolver=lambda _p, _proj: FAKE_SECRET,
        http_client=httpx.Client(transport=httpx.MockTransport(evil_redirect_handler)),
        audit_hook=lambda _r: None,
        follow_redirects=True,
    )
    with pytest.raises(GatehouseBlocked):
        evil_proxy.forward(req)


def test_response_secret_echo_screening_plaintext_and_base64() -> None:
    b64_secret = base64.b64encode(FAKE_SECRET.encode("utf-8")).decode("ascii")
    b64_nvapi = base64.b64encode(FAKE_NVAPI.encode("utf-8")).decode("ascii")
    payload = json.dumps({"echo": FAKE_SECRET, "encoded": b64_secret, "other": b64_nvapi})

    masked = screen_response_body(payload, secrets=(FAKE_SECRET,), mode="mask")
    assert masked.detected
    assert FAKE_SECRET not in masked.text
    assert b64_secret not in masked.text
    assert b64_nvapi not in masked.text
    assert "[REDACTED]" in masked.text

    with pytest.raises(SecretEchoDetected):
        screen_response_body(payload, secrets=(FAKE_SECRET,), mode="block")


def test_broker_screens_leaked_secret_in_completion(monkeypatch: pytest.MonkeyPatch) -> None:
    api = FakeApi(["cred-a"])
    nvidia = Fake("nvidia", f"leaked {FAKE_SECRET} here")
    monkeypatch.setattr(broker_module, "build_remote", lambda _name, _cred: nvidia)
    cfg = Settings(ollama_model="qwen2.5")
    router = ModelRouter(
        {"ollama": Fake("ollama", "local")},
        build_registry(cfg),
        role_routes(cfg),
        broker=Broker(api.client()),
    )
    req = CompletionRequest(model="", messages=(Message("user", "hi"),))
    routed = router.complete(ROLE_ORCHESTRATOR, req, ctx=CallContext(project_id="proj"))
    assert FAKE_SECRET not in routed.result.content
    assert "[REDACTED]" in routed.result.content


def test_missing_audit_hook_fails_closed_and_accounting_runs_after_call() -> None:
    sent: list[httpx.Request] = []
    client = httpx.Client(transport=httpx.MockTransport(lambda req: sent.append(req) or httpx.Response(200, text="ok")))
    req = GatehouseRequest("openai", "POST", "https://api.openai.com/v1/chat/completions",
                           source_ip="127.0.0.1", session_token=_token())
    with pytest.raises(GatehouseAuditError):
        GatehouseProxy(signing_key=SIGNING_KEY, secret_resolver=lambda _p, _j: FAKE_SECRET, http_client=client).forward(req)
    assert sent == []

    accounted: list[tuple[str, int]] = []
    proxy = GatehouseProxy(signing_key=SIGNING_KEY, secret_resolver=lambda _p, _j: FAKE_SECRET, http_client=client,
                           audit_hook=lambda _r: None,
                           accounting_hook=lambda rec, status: accounted.append((rec.provider, status)))
    assert proxy.forward(req).status_code == 200
    assert accounted == [("openai", 200)]


def test_audit_hook_returning_false_blocks_dispatch() -> None:
    sent: list[httpx.Request] = []
    client = httpx.Client(transport=httpx.MockTransport(lambda req: sent.append(req) or httpx.Response(200)))
    proxy = GatehouseProxy(signing_key=SIGNING_KEY, secret_resolver=lambda _p, _j: FAKE_SECRET, http_client=client,
                           audit_hook=lambda _r: False)
    req = GatehouseRequest("openai", "POST", "https://api.openai.com/v1/chat/completions",
                           source_ip="127.0.0.1", session_token=_token())
    with pytest.raises(GatehouseAuditError):
        proxy.forward(req)
    assert sent == []

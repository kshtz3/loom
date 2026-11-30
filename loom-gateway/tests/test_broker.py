"""Server-side credential resolution: pool credential per call, failover on 429/5xx, metering, no secret leaks."""
import json
import logging

import httpx
import pytest

import broker as broker_module
from broker import ApiClient, Broker, CallContext
from config import Settings
from broker import CredentialUnavailable
from providers.contracts import CompletionChunk, CompletionRequest, Message, Usage
from providers.wire_errors import WireError
from registry import ROLE_ORCHESTRATOR, Route, build_registry, role_routes
from router import ModelRouter
from test_router import Fake

TOKEN = "gateway-token-0123456789abcdef"
SECRETS = {"cred-a": "sk-secret-AAAA", "cred-b": "sk-secret-BBBB"}
REQ = CompletionRequest(model="", messages=(Message("user", "hi"),))
CTX = CallContext(project_id="proj", task_id="task-1")
OLLAMA = Route("ollama", "qwen2.5")


class FakeApi:
    """loom-api as the gateway sees it, served through a real httpx client over a mock transport."""

    def __init__(self, pool: list[str], allowed: bool = True) -> None:
        self.pool, self.allowed = pool, allowed
        self.resolved: list[list[str]] = []
        self.usage: list[dict] = []
        self.tokens: set[str | None] = set()

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.tokens.add(request.headers.get("x-loom-gateway-token"))
        body = json.loads(request.content)
        if request.url.path == "/api/internal/gateway/credential":
            self.resolved.append(body["exclude"])
            left = [c for c in self.pool if c not in body["exclude"]]
            found = {"credential_id": left[0], "provider": body["provider"], "secret": SECRETS[left[0]]} if left else None
            return httpx.Response(200, json={"credential": found})
        if request.url.path == "/api/usage/check":
            return httpx.Response(200, json={"allowed": self.allowed})
        self.usage.append(body)
        return httpx.Response(201, json={})

    def client(self) -> ApiClient:
        http = httpx.Client(base_url="http://loom-api:8000", transport=httpx.MockTransport(self.handle))
        return ApiClient("http://loom-api:8000", TOKEN, http)


def _router(api: FakeApi, nvidia: Fake, monkeypatch: pytest.MonkeyPatch, ollama: Fake | None = None) -> ModelRouter:
    monkeypatch.setattr(broker_module, "build_remote", lambda name, cred: nvidia)
    cfg = Settings(ollama_model="qwen2.5")
    return ModelRouter({"ollama": ollama or Fake("ollama", "local")}, build_registry(cfg), role_routes(cfg),
                       broker=Broker(api.client()))


def test_call_uses_a_pool_credential_and_records_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    api = FakeApi(["cred-a"])
    routed = _router(api, Fake("nvidia", "from-nemotron"), monkeypatch).complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX)
    assert routed.result.content == "from-nemotron" and not routed.fallback
    assert api.tokens == {TOKEN}
    assert api.usage[0]["credential_id"] == "cred-a" and api.usage[0]["task_id"] == "task-1"
    assert api.usage[0]["input_tokens"] == 1 and api.usage[0]["call_id"]


def test_failover_on_429_retries_once_with_another_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    api = FakeApi(["cred-a", "cred-b"])
    nvidia = Fake("nvidia", WireError("nvidia", "rate_limited", "x", 429), "ok")
    router = _router(api, nvidia, monkeypatch)
    routed = router.complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX)
    assert routed.result.content == "ok" and not routed.fallback
    assert api.resolved == [[], ["cred-a"]]
    assert api.usage[0]["credential_id"] == "cred-b"
    assert router.broker.failovers[0]["failed_credential_id"] == "cred-a"


def test_second_failure_falls_back_to_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    api = FakeApi(["cred-a", "cred-b"])
    nvidia = Fake("nvidia", WireError("nvidia", "server_error", "x", 503))
    routed = _router(api, nvidia, monkeypatch).complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX)
    assert routed.route == OLLAMA and routed.fallback and len(api.resolved) == 2


def test_empty_pool_falls_back_and_never_builds_a_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    api = FakeApi([])
    nvidia = Fake("nvidia", "never")
    routed = _router(api, nvidia, monkeypatch).complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX)
    assert routed.route == OLLAMA and routed.attempts[0].outcome == "no_headroom" and nvidia.calls == []


def test_budget_stop_skips_the_remote_call(monkeypatch: pytest.MonkeyPatch) -> None:
    api = FakeApi(["cred-a"], allowed=False)
    nvidia = Fake("nvidia", "never")
    routed = _router(api, nvidia, monkeypatch).complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX)
    assert routed.route == OLLAMA and routed.attempts[0].outcome == "over_budget" and nvidia.calls == []


def test_no_project_means_no_remote_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    api = FakeApi(["cred-a"])
    routed = _router(api, Fake("nvidia", "never"), monkeypatch).complete(ROLE_ORCHESTRATOR, REQ)
    assert routed.route == OLLAMA and routed.attempts[0].outcome == "no_credential" and api.resolved == []


def test_api_outage_falls_back_without_marking_model_unhealthy(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    http = httpx.Client(base_url="http://loom-api:8000", transport=httpx.MockTransport(down))
    monkeypatch.setattr(broker_module, "build_remote", lambda name, cred: Fake("nvidia", "never"))
    cfg = Settings(ollama_model="qwen2.5")
    router = ModelRouter({"ollama": Fake("ollama", "local")}, build_registry(cfg), role_routes(cfg),
                         broker=Broker(ApiClient("http://loom-api:8000", TOKEN, http)))
    for _ in range(4):
        assert router.complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX).route == OLLAMA
    assert router.health.is_healthy(Route("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b"))


def test_secret_never_reaches_logs_or_failover_record(monkeypatch: pytest.MonkeyPatch,
                                                      caplog: pytest.LogCaptureFixture) -> None:
    api = FakeApi(["cred-a", "cred-b"])
    nvidia = Fake("nvidia", WireError("nvidia", "rate_limited", "x", 429), "ok")
    router = _router(api, nvidia, monkeypatch)
    with caplog.at_level(logging.DEBUG):
        routed = router.complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX)
    seen = caplog.text + json.dumps(list(router.broker.failovers)) + json.dumps(routed.result.content)
    assert not any(secret in seen for secret in SECRETS.values())

class UsageStream(Fake):
    """Streams text chunks and reports token usage on the last one, as OpenAI-style providers do."""

    def stream(self, request: CompletionRequest):
        yield CompletionChunk("he")
        yield CompletionChunk("llo", "stop", Usage(7, 3))


def test_stream_records_usage_reported_on_the_final_chunk(monkeypatch: pytest.MonkeyPatch) -> None:
    api = FakeApi(["cred-a"])
    router = _router(api, UsageStream("nvidia", "x"), monkeypatch)
    routed = router.stream(ROLE_ORCHESTRATOR, REQ, ctx=CTX)
    assert "".join(chunk.delta for chunk in routed) == "hello"
    assert api.usage[0]["input_tokens"] == 7 and api.usage[0]["output_tokens"] == 3
    assert api.usage[0]["credential_id"] == "cred-a"


def test_unsupported_provider_has_no_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(broker_module, "build_remote", lambda name, cred: None)
    with pytest.raises(CredentialUnavailable) as caught:
        Broker(FakeApi(["cred-a"]).client()).run("nvidia", "m", CTX, lambda provider, lease: "never")
    assert caught.value.kind == "no_credential"


def test_usage_record_failure_is_logged_not_raised(monkeypatch: pytest.MonkeyPatch,
                                                   caplog: pytest.LogCaptureFixture) -> None:
    api = FakeApi(["cred-a"])
    original = api.handle

    def failing(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/usage"):
            return httpx.Response(500, json={"error": "down"})
        return original(request)

    http = httpx.Client(base_url="http://loom-api:8000", transport=httpx.MockTransport(failing))
    monkeypatch.setattr(broker_module, "build_remote", lambda name, cred: Fake("nvidia", "ok"))
    cfg = Settings(ollama_model="qwen2.5")
    router = ModelRouter({"ollama": Fake("ollama", "local")}, build_registry(cfg), role_routes(cfg),
                         broker=Broker(ApiClient("http://loom-api:8000", TOKEN, http)))
    with caplog.at_level(logging.WARNING):
        routed = router.complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX)
    assert routed.result.content == "ok" and "was not recorded" in caplog.text

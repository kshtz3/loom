"""Model router: Nemotron first, Ollama fallback, health exclusion, planning, and the HTTP routes."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, strategies as st

from conftest import AUTH
from config import Settings
from main import app
from providers.contracts import (
    CompletionChunk, CompletionRequest, CompletionResult, EmbeddingRequest, EmbeddingResult, Message,
    ModelCapabilities, Usage,
)
from providers.factory import ProviderCredential, build_providers
from providers.ollama import ModelNotInstalled, OllamaError
from providers.wire_errors import ProviderError, WireError
from registry import ROLE_ORCHESTRATOR, ROLE_VISION, Route, build_registry, role_routes
from router import ModelRouter, NoRouteAvailable
from routing.health import HealthTracker

NEMO = "nvidia/nemotron-3.5-super-vl-120b-a12b"
NVIDIA = Route("nvidia", NEMO)
OLLAMA = Route("ollama", "qwen2.5")
REQ = CompletionRequest(model="", messages=(Message("user", "hi"),))


class Fake:
    """A provider whose replies are scripted: an exception to raise or a string to answer with."""

    def __init__(self, name: str, *script) -> None:
        self.name = name
        self.script = list(script)
        self.calls: list[str] = []
        self.healthy = True

    def _next(self):
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(step, Exception):
            raise step
        return step

    def complete(self, request: CompletionRequest) -> CompletionResult:
        self.calls.append(request.model)
        return CompletionResult(request.model, self._next(), Usage(1, 1), "stop")

    def stream(self, request: CompletionRequest):
        self.calls.append(request.model)
        step = self._next()
        if isinstance(step, list):
            for item in step:
                if isinstance(item, Exception):
                    raise item
                yield CompletionChunk(item)
        else:
            yield CompletionChunk(step, "stop")

    def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        self.calls.append(request.model)
        self._next()
        return EmbeddingResult(request.model, tuple((1.0,) for _ in request.inputs))

    def capabilities(self, model: str) -> ModelCapabilities:
        return ModelCapabilities(provider=self.name, model=model, locality="remote")

    def is_healthy(self) -> bool:
        return self.healthy


def _cfg(**values) -> Settings:
    return Settings(**{"ollama_model": "qwen2.5", **values})


def _router(nvidia: Fake | None, ollama: Fake, **kw) -> ModelRouter:
    cfg = _cfg()
    providers = {"ollama": ollama, **({"nvidia": nvidia} if nvidia else {})}
    return ModelRouter(providers, build_registry(cfg), role_routes(cfg), **kw)


def test_defaults_name_nemotron_and_qwen() -> None:
    assert Settings().nvidia_model == NEMO and _cfg().ollama_model == "qwen2.5"


def test_orchestrator_uses_nemotron_first() -> None:
    nvidia, ollama = Fake("nvidia", "from-nemotron"), Fake("ollama", "from-ollama")
    routed = _router(nvidia, ollama).complete(ROLE_ORCHESTRATOR, REQ)
    assert (routed.result.content, routed.route, routed.fallback) == ("from-nemotron", NVIDIA, False)
    assert nvidia.calls == [NEMO] and ollama.calls == []


def test_no_credential_or_headroom_falls_back_and_records_it() -> None:
    ollama = Fake("ollama", "local")
    events = []
    router = _router(None, ollama, on_fallback=events.append)
    routed = router.complete(ROLE_ORCHESTRATOR, REQ)
    assert routed.route == OLLAMA and routed.fallback and routed.attempts[0].outcome == "no_credential"
    assert events[0].reason == "no_credential" and events[0].primary == NVIDIA and list(router.fallbacks) == events
    nvidia = Fake("nvidia", "never")
    routed = _router(nvidia, Fake("ollama", "local"), headroom=lambda provider: False).complete(ROLE_ORCHESTRATOR, REQ)
    assert routed.route == OLLAMA and routed.attempts[0].outcome == "no_headroom" and nvidia.calls == []


@pytest.mark.parametrize("error", [WireError("nvidia", "rate_limited", "x", 429),
                                   WireError("nvidia", "server_error", "x", 503), WireError("nvidia", "auth", "x", 401)])
def test_failure_on_nemotron_falls_back(error: ProviderError) -> None:
    router = _router(Fake("nvidia", error), Fake("ollama", "local"))
    routed = router.complete(ROLE_ORCHESTRATOR, REQ)
    assert routed.route == OLLAMA and routed.fallback and routed.attempts[0].outcome == error.kind
    assert router.fallbacks[0].reason == error.kind


def test_bad_request_is_raised_not_retried_elsewhere() -> None:
    ollama = Fake("ollama", "local")
    with pytest.raises(WireError):
        _router(Fake("nvidia", WireError("nvidia", "bad_request", "x", 400)), ollama).complete(ROLE_ORCHESTRATOR, REQ)
    assert ollama.calls == []


def test_all_routes_failing_raises_a_retryable_503() -> None:
    router = _router(Fake("nvidia", WireError("nvidia", "timeout", "x")), Fake("ollama", OllamaError("down", True)))
    with pytest.raises(NoRouteAvailable) as caught:
        router.complete(ROLE_ORCHESTRATOR, REQ)
    assert caught.value.status_code == 503 and caught.value.retryable
    assert [a.outcome for a in caught.value.attempts] == ["timeout", "unavailable"]


def test_wire_and_ollama_errors_share_one_classification() -> None:
    assert isinstance(OllamaError("x", True), ProviderError) and isinstance(WireError("p", "timeout", "x"), ProviderError)
    cases = [(OllamaError("x", True, 429), "rate_limited", True), (OllamaError("x", True, 503), "server_error", True),
             (OllamaError("x", True), "unavailable", True), (OllamaError("x", False), "bad_request", False),
             (OllamaError("x", True, kind="timeout"), "timeout", True), (ModelNotInstalled("x"), "unsupported", False)]
    assert [(e.kind, e.retryable) for e, _, _ in cases] == [(k, r) for _, k, r in cases]


def test_three_consecutive_failures_exclude_a_model_until_a_probe_succeeds() -> None:
    nvidia = Fake("nvidia", WireError("nvidia", "server_error", "x", 500))
    ollama = Fake("ollama", "local")
    router = _router(nvidia, ollama)
    for _ in range(3):
        router.complete(ROLE_ORCHESTRATOR, REQ)
    assert nvidia.calls == [NEMO] * 3 and router.health.unhealthy() == [NVIDIA]
    assert router.complete(ROLE_ORCHESTRATOR, REQ).attempts[0].outcome == "unhealthy" and len(nvidia.calls) == 3
    nvidia.healthy = False
    router.run_probes()
    assert router.health.unhealthy() == [NVIDIA]
    nvidia.healthy = True
    nvidia.script = ["back"]
    router.run_probes()
    assert router.complete(ROLE_ORCHESTRATOR, REQ).route == NVIDIA


def test_a_success_resets_the_failure_streak() -> None:
    nvidia = Fake("nvidia", WireError("nvidia", "server_error", "x"), WireError("nvidia", "server_error", "x"), "ok")
    router = _router(nvidia, Fake("ollama", "local"))
    for _ in range(4):
        router.complete(ROLE_ORCHESTRATOR, REQ)
    assert router.health.is_healthy(NVIDIA)


@given(st.integers(min_value=0, max_value=10), st.integers(min_value=1, max_value=5))
def test_health_property_unhealthy_exactly_at_threshold(failures: int, threshold: int) -> None:
    tracker = HealthTracker(threshold)
    for _ in range(failures):
        tracker.record_failure(NVIDIA)
    assert tracker.is_healthy(NVIDIA) == (failures < threshold)
    tracker.record_probe(NVIDIA, True)
    assert tracker.is_healthy(NVIDIA)


def test_budget_and_context_length_exclude_routes() -> None:
    nvidia = Fake("nvidia", "big")
    router = _router(nvidia, Fake("ollama", "local"), budget_ok=lambda route: route.provider != "nvidia")
    routed = router.complete(ROLE_ORCHESTRATOR, REQ)
    assert routed.route == OLLAMA and routed.attempts[0].outcome == "over_budget"
    router = _router(nvidia, Fake("ollama", "local"))
    router.registry.register(ModelCapabilities(provider="nvidia", model=NEMO, locality="remote", verified=True,
                                               context_window=8, vision="no"))
    long = CompletionRequest(model="", messages=(Message("user", "x" * 400),))
    assert router.complete(ROLE_ORCHESTRATOR, long).attempts[0].outcome == "context_too_long"
    with pytest.raises(NoRouteAvailable) as caught:
        router.complete(ROLE_VISION, REQ)
    assert caught.value.attempts[0].outcome == "no_vision"


def test_other_roles_follow_project_preference_then_remote_before_local() -> None:
    other = Fake("openrouter", "pref")
    cfg = _cfg()
    registry = build_registry(cfg)
    registry.register(ModelCapabilities(provider="openrouter", model="m1", locality="remote"))
    nvidia, ollama = Fake("nvidia", "n"), Fake("ollama", "o")
    router = ModelRouter({"ollama": ollama, "nvidia": nvidia, "openrouter": other}, registry, role_routes(cfg))
    assert router.complete("coder", REQ).route == NVIDIA
    assert router.complete("coder", REQ, Route("openrouter", "m1")).route == Route("openrouter", "m1")
    assert router.complete(ROLE_ORCHESTRATOR, REQ, Route("openrouter", "m1")).route == NVIDIA


def test_stream_falls_back_before_the_first_chunk_but_not_after() -> None:
    router = _router(Fake("nvidia", WireError("nvidia", "unavailable", "x")), Fake("ollama", ["a", "b"]))
    started = router.stream(ROLE_ORCHESTRATOR, REQ)
    assert started.route == OLLAMA and started.fallback and [c.delta for c in started] == ["a", "b"]
    midway = _router(Fake("nvidia", ["a", WireError("nvidia", "server_error", "cut")]), Fake("ollama", "o"))
    started = midway.stream(ROLE_ORCHESTRATOR, REQ)
    seen = []
    with pytest.raises(WireError):
        for chunk in started:
            seen.append(chunk.delta)
    assert seen == ["a"] and started.route == NVIDIA and midway.health.snapshot()[0]["consecutive_failures"] == 1


def test_embed_goes_through_the_router() -> None:
    routed = _router(Fake("nvidia", WireError("nvidia", "unsupported", "no embeddings")), Fake("ollama", "x")).embed(
        EmbeddingRequest("", ("a", "b")))
    assert routed.route == OLLAMA and routed.result.model == "qwen2.5" and len(routed.result.vectors) == 2


# HTTP routes

@pytest.fixture
def client():
    original = app.state.router
    yield TestClient(app, headers=AUTH)
    app.state.router = original


BODY = {"messages": [{"role": "user", "content": "hi"}]}


def test_routes_complete_stream_embed_and_health(client: TestClient) -> None:
    app.state.router = _router(Fake("nvidia", WireError("nvidia", "rate_limited", "x", 429)), Fake("ollama", ["he", "llo"]))
    done = client.post("/v1/complete", json=BODY).json()
    assert done["route"]["provider"] == "ollama" and done["route"]["fallback"] is True
    assert done["route"]["skipped_or_failed"] == [{"provider": "nvidia", "model": NEMO, "outcome": "rate_limited"}]
    app.state.router = _router(None, Fake("ollama", ["he", "llo"]))
    text = client.post("/v1/stream", json=BODY).text
    events = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]
    assert [e["type"] for e in events] == ["route", "chunk", "chunk", "done"]
    assert events[0]["fallback"] is True and "".join(e["delta"] for e in events[1:3]) == "hello"
    embedded = client.post("/v1/embed", json={"inputs": ["a"]}).json()
    assert embedded["vectors"] == [[1.0]] and embedded["route"]["provider"] == "ollama"
    assert client.get("/v1/router/health").json()["fallbacks"][0]["served"]["provider"] == "ollama"


def test_routes_report_errors_in_the_envelope(client: TestClient) -> None:
    app.state.router = _router(None, Fake("ollama", OllamaError("down", True)))
    reply = client.post("/v1/complete", json=BODY)
    assert reply.status_code == 503 and reply.json()["error"]["code"] == "no_route_available"
    assert reply.json()["error"]["retryable"] is True
    assert client.post("/v1/complete", json={"messages": []}).status_code == 422


# real adapters against fake servers

def _serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


class FakeNvidia(BaseHTTPRequestHandler):
    status = 200

    def log_message(self, *args) -> None:
        pass

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        payload = {"model": NEMO, "choices": [{"message": {"content": "nemotron"}, "finish_reason": "stop"}]}
        raw = json.dumps(payload if self.status == 200 else {"error": "x"}).encode()
        self.send_response(self.status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class FakeOllama(FakeNvidia):
    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        raw = json.dumps({"model": "qwen2.5", "message": {"content": "qwen"}, "done": True}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.mark.parametrize("status,expected,fallback", [(200, "nemotron", False), (429, "qwen", True),
                                                      (503, "qwen", True)])
def test_real_adapters_nemotron_then_ollama(status: int, expected: str, fallback: bool) -> None:
    FakeNvidia.status = status
    nvidia_srv, nvidia_url = _serve(FakeNvidia)
    ollama_srv, ollama_url = _serve(FakeOllama)
    try:
        cfg = _cfg(ollama_url=ollama_url)
        providers = build_providers(cfg, {"nvidia": ProviderCredential("k", nvidia_url + "/v1")})
        router = ModelRouter(providers, build_registry(cfg), role_routes(cfg))
        routed = router.complete(ROLE_ORCHESTRATOR, REQ)
        assert (routed.result.content, routed.fallback) == (expected, fallback)
    finally:
        nvidia_srv.shutdown()
        ollama_srv.shutdown()


def test_factory_builds_only_ollama_without_credentials_and_hides_keys() -> None:
    assert list(build_providers(_cfg())) == ["ollama"]
    cred = ProviderCredential("sk-secret", "http://x")
    assert "sk-secret" not in repr(cred)
    built = build_providers(_cfg(), {"openai": cred, "anthropic": cred, "gemini": cred, "unknown": cred})
    assert sorted(built) == ["anthropic", "gemini", "ollama", "openai"]

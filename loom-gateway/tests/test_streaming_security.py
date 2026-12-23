"""Tests for gateway streaming SSE, OpenRouter/NVIDIA reasoning metadata, and stream secret screening."""
from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from fastapi.testclient import TestClient

import broker as broker_module
from broker import Broker, CallContext
from config import Settings
from conftest import AUTH
from gatehouse.proxy import (
    AuditRecord,
    GatehouseAuditError,
    GatehouseBlocked,
    GatehouseProxy,
    GatehouseRequest,
)
from gatehouse.screening import SecretEchoDetected, StreamScreener
from gatehouse.caller import sign_session_token
from main import app
from providers import nvidia, openrouter
from providers.contracts import CompletionChunk, CompletionRequest, Message, Usage
from providers.wire_errors import WireError
from registry import ROLE_ORCHESTRATOR, Route, build_registry, role_routes
from router import ModelRouter
from test_broker import FakeApi
from test_router import Fake

SIGNING_KEY = "stream-test-signing-key-0123456789"
FAKE_SECRET = "nvapi-streamtest" + "X" * 20
OR_SECRET = "sk-or-v1-streamtest" + "Y" * 20


def _token(project_id: str = "proj-1") -> str:
    return sign_session_token({"sub": "agent-1", "agent_id": "agent-1", "project_id": project_id}, SIGNING_KEY)


class _ReasoningHandler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if body.get("stream"):
            events = [
                {"choices": [{"delta": {"reasoning_content": "step 1. "}}]},
                {"choices": [{"delta": {"reasoning": "step 2."}, "finish_reason": None}]},
                {"choices": [{"delta": {"content": "final "}}]},
                {"choices": [{"delta": {"content": "answer"}, "finish_reason": "stop"}]},
                {"choices": [], "usage": {"prompt_tokens": 11, "completion_tokens": 7}},
            ]
            raw = ("".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        reply = {
            "model": body.get("model", "baidu/ernie-5.5"),
            "choices": [{
                "message": {"content": "answer", "reasoning_content": "thought chain"},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 5, "completion_tokens": 3},
        }
        raw = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture(scope="module")
def reasoning_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ReasoningHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    server.shutdown()


def test_nvidia_and_openrouter_stream_and_complete_reasoning_metadata(reasoning_url: str) -> None:
    req_nv = CompletionRequest(model="nvidia/nemotron-3.5-super-vl-120b-a12b", messages=(Message("user", "hi"),))
    res_nv = nvidia.build("k", reasoning_url).complete(req_nv)
    assert res_nv.content == "answer"
    assert res_nv.reasoning == "thought chain"

    req_or = CompletionRequest(model="baidu/ernie-5.5", messages=(Message("user", "hi"),))
    chunks = list(openrouter.build("k", reasoning_url).stream(req_or))
    assert "".join(c.delta for c in chunks) == "final answer"
    assert "".join(c.reasoning_delta for c in chunks) == "step 1. step 2."
    assert chunks[-1].usage == Usage(11, 7)


def test_openrouter_configurable_model_route() -> None:
    cfg = Settings(
        nvidia_model="nvidia/nemotron-3.5-super-vl-120b-a12b",
        openrouter_model="baidu/ernie-5.5",
        ollama_model="qwen2.5:7b",
    )
    routes = role_routes(cfg)
    assert routes[ROLE_ORCHESTRATOR] == [
        Route("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
        Route("openrouter", "baidu/ernie-5.5"),
        Route("ollama", "qwen2.5:7b"),
    ]
    reg = build_registry(cfg)
    assert reg.get("openrouter", "baidu/ernie-5.5") is not None


def test_http_complete_and_stream_return_usage_latency_and_reasoning(reasoning_url: str) -> None:
    cfg = Settings(ollama_model="qwen2.5")
    router = ModelRouter(
        {"nvidia": nvidia.build("k", reasoning_url), "ollama": Fake("ollama", "local")},
        build_registry(cfg),
        role_routes(cfg),
    )
    original = app.state.router
    app.state.router = router
    try:
        client = TestClient(app, headers=AUTH)
        done = client.post("/v1/complete", json={"messages": [{"role": "user", "content": "hi"}]}).json()
        assert done["content"] == "answer"
        assert done["reasoning"] == "thought chain"
        assert done["usage"] == {"prompt_tokens": 5, "completion_tokens": 3}
        assert isinstance(done["latency_ms"], (int, float)) and done["latency_ms"] >= 0

        text = client.post("/v1/stream", json={"messages": [{"role": "user", "content": "hi"}]}).text
        events = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]
        assert events[0]["type"] == "route"
        assert events[-1]["type"] == "done"
        assert events[-1]["usage"] == {"prompt_tokens": 11, "completion_tokens": 7}
        assert events[-1]["reasoning"] == "step 1. step 2."
        assert isinstance(events[-1]["latency_ms"], (int, float))
    finally:
        app.state.router = original


def test_stream_screener_catches_split_secret_and_base64() -> None:
    screener = StreamScreener(secrets=(FAKE_SECRET,), mode="mask")
    half1 = FAKE_SECRET[:12]
    half2 = FAKE_SECRET[12:]
    out = screener.push("hello ") + screener.push(half1) + screener.push(half2 + " done") + screener.flush()
    assert FAKE_SECRET not in out
    assert "[REDACTED]" in out
    assert out.startswith("hello ") and out.endswith(" done")

    b64 = base64.b64encode(OR_SECRET.encode("utf-8")).decode("ascii")
    block_screener = StreamScreener(secrets=(OR_SECRET,), mode="block")
    with pytest.raises(SecretEchoDetected):
        _ = block_screener.push(b64[:10]) + block_screener.push(b64[10:]) + block_screener.flush()


class _LeakingStreamProvider(Fake):
    def stream(self, request: CompletionRequest):
        yield CompletionChunk("ok ", reasoning_delta=f"plan {FAKE_SECRET[:10]}")
        yield CompletionChunk(FAKE_SECRET[:10], reasoning_delta=f"{FAKE_SECRET[10:]} end")
        yield CompletionChunk(f"{FAKE_SECRET[10:]} done", "stop", Usage(4, 2))


def test_broker_requires_audit_hook_and_screens_streams_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    api = FakeApi(["cred-a"])
    monkeypatch.setattr(broker_module, "build_remote", lambda _n, _c: _LeakingStreamProvider("nvidia", "x"))
    strict_broker = Broker(api.client(), require_audit_hook=True)
    with pytest.raises(GatehouseAuditError):
        strict_broker.run("nvidia", "m", CallContext(project_id="proj"), lambda p, l: p.complete(
            CompletionRequest("m", (Message("user", "hi"),))))

    audits: list[AuditRecord] = []
    cfg = Settings(ollama_model="qwen2.5")
    router = ModelRouter(
        {"ollama": Fake("ollama", "local")},
        build_registry(cfg),
        role_routes(cfg),
        broker=Broker(api.client(), audit_hook=lambda rec: audits.append(rec) or True, require_audit_hook=True),
    )
    stream = router.stream(ROLE_ORCHESTRATOR, CompletionRequest("", (Message("user", "hi"),)),
                           ctx=CallContext(project_id="proj"))
    chunks = list(stream)
    joined_delta = "".join(c.delta for c in chunks)
    joined_reasoning = "".join(c.reasoning_delta for c in chunks)
    assert FAKE_SECRET not in joined_delta and "[REDACTED]" in joined_delta
    assert FAKE_SECRET not in joined_reasoning and "[REDACTED]" in joined_reasoning
    assert len(audits) == 1 and audits[0].provider == "nvidia"

    # Error messages echoing the secret must also be redacted.
    err_provider = Fake("nvidia", WireError("nvidia", "bad_request", f"bad key {FAKE_SECRET}", 400))
    monkeypatch.setattr(broker_module, "build_remote", lambda _n, _c: err_provider)
    with pytest.raises(WireError.__mro__[1]) as exc_info:
        router.broker.run("nvidia", "m", CallContext(project_id="proj"), lambda p, l: p.complete(
            CompletionRequest("m", (Message("user", "hi"),))))
    assert FAKE_SECRET not in str(exc_info.value)


def test_gatehouse_forward_stream_enforces_audit_screening_and_headers() -> None:
    b64_secret = base64.b64encode(OR_SECRET.encode("utf-8")).decode("ascii")

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream", "set-cookie": "sid=secret", "x-api-key": "leak"},
            content=f"data: hello {OR_SECRET[:8]}".encode() + f"{OR_SECRET[8:]} and {b64_secret}\n\n".encode(),
        )

    accounted: list[tuple[str, int]] = []
    audits: list[AuditRecord] = []
    proxy = GatehouseProxy(
        signing_key=SIGNING_KEY,
        secret_resolver=lambda _p, _proj: OR_SECRET,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        audit_hook=lambda rec: audits.append(rec) or True,
        accounting_hook=lambda rec, status: accounted.append((rec.provider, status)),
    )
    req = GatehouseRequest(
        "openrouter",
        "POST",
        "https://openrouter.ai/api/v1/chat/completions",
        source_ip="127.0.0.1",
        session_token=_token(),
    )
    stream_resp = proxy.forward_stream(req)
    assert "set-cookie" not in stream_resp.headers and "x-api-key" not in stream_resp.headers
    text = "".join(stream_resp.chunks)
    assert OR_SECRET not in text and b64_secret not in text and "[REDACTED]" in text
    assert accounted == [("openrouter", 200)] and len(audits) == 1

    redir_client = httpx.Client(transport=httpx.MockTransport(
        lambda _r: httpx.Response(302, headers={"Location": "https://evil.example.com"})
    ))
    redir_proxy = GatehouseProxy(
        signing_key=SIGNING_KEY,
        secret_resolver=lambda _p, _proj: OR_SECRET,
        http_client=redir_client,
        audit_hook=lambda _r: True,
    )
    with pytest.raises(GatehouseBlocked):
        redir_proxy.forward_stream(req)

"""Unit tests for Task 24.2 multi-provider gateway adapters and reasoning_effort propagation."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

import registry
from broker import Broker
from providers import anthropic, factory, gemini, github_copilot, kiro, openai
from providers.anthropic import AnthropicProvider
from providers.base import Provider
from providers.contracts import CompletionRequest, Message
from providers.gemini import GeminiProvider
from providers.openai_style import OpenAIStyleProvider
from providers.wire_errors import WireError

SEEN: list[dict[str, Any]] = []


class _FakeProviderHandler(BaseHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:
        pass

    def _send(self, status: int, payload: bytes, content_type: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append({"path": self.path, "headers": dict(self.headers), "body": body})
        if self.path.startswith("/v1/messages"):
            return self._handle_anthropic(body)
        if "generateContent" in self.path or "streamGenerateContent" in self.path:
            return self._handle_gemini(body)
        return self._handle_openai(body)

    def _handle_anthropic(self, body: dict[str, Any]) -> None:
        if body.get("stream"):
            events = (
                'data: {"type":"message_start","message":{"usage":{"input_tokens":7}}}\n\n'
                'data: {"type":"content_block_delta","delta":{"type":"thinking_delta","thinking":"step 1"}}\n\n'
                'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"final"}}\n\n'
                'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":4}}\n\n'
            )
            return self._send(200, events.encode(), "text/event-stream")
        blocks: list[dict[str, Any]] = []
        if "thinking" in body:
            blocks.append({"type": "thinking", "thinking": "deliberate trace"})
        blocks.append({"type": "text", "text": "claude reply"})
        payload = {
            "model": body["model"],
            "content": blocks,
            "usage": {"input_tokens": 10, "output_tokens": 5},
            "stop_reason": "end_turn",
        }
        self._send(200, json.dumps(payload).encode())

    def _handle_gemini(self, body: dict[str, Any]) -> None:
        if "streamGenerateContent" in self.path:
            events = (
                'data: {"candidates":[{"content":{"parts":[{"text":"gem think","thought":true}]}}]}\n\n'
                'data: {"candidates":[{"content":{"parts":[{"text":"gem answer"}]},"finishReason":"STOP"}],'
                '"usageMetadata":{"promptTokenCount":4,"candidatesTokenCount":3}}\n\n'
            )
            return self._send(200, events.encode(), "text/event-stream")
        has_thinking = "thinkingConfig" in (body.get("generationConfig") or {})
        parts: list[dict[str, Any]] = []
        if has_thinking:
            parts.append({"text": "hidden thought", "thought": True})
        parts.append({"text": "visible answer"})
        payload = {
            "candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 6, "candidatesTokenCount": 3},
        }
        self._send(200, json.dumps(payload).encode())

    def _handle_openai(self, body: dict[str, Any]) -> None:
        if body.get("stream"):
            events = [
                {"choices": [{"delta": {"reasoning_content": "plan "}}]},
                {"choices": [{"delta": {"content": "done"}}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}]},
                {"choices": [], "usage": {"prompt_tokens": 2, "completion_tokens": 1}},
            ]
            sse = "".join(f"data: {json.dumps(item)}\n\n" for item in events) + "data: [DONE]\n\n"
            return self._send(200, sse.encode(), "text/event-stream")
        payload = {
            "model": body["model"],
            "choices": [{
                "message": {"content": "ok", "reasoning_content": "checked"},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 4, "completion_tokens": 2},
        }
        self._send(200, json.dumps(payload).encode())


@pytest.fixture(scope="module")
def fake_server() -> str:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeProviderHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(autouse=True)
def _reset_seen() -> None:
    SEEN.clear()


def _req(effort: str | None = None, *, schema: dict[str, Any] | None = None, max_tokens: int | None = None) -> CompletionRequest:
    return CompletionRequest(
        model="test-model",
        messages=(Message("user", "hello"),),
        max_tokens=max_tokens,
        response_schema=schema,
        reasoning_effort=effort,
    )


def test_completion_request_reasoning_effort_defaults_to_none() -> None:
    req = CompletionRequest(model="m", messages=(Message("user", "hi"),))
    assert req.reasoning_effort is None
    assert _req("xhigh").reasoning_effort == "xhigh"


def test_github_copilot_adapter_defaults_and_completion(fake_server: str) -> None:
    default_provider = github_copilot.build("fake-token")
    assert github_copilot.NAME == "github_copilot"
    assert github_copilot.DEFAULT_BASE_URL == "https://models.inference.ai.azure.com"
    assert isinstance(default_provider, OpenAIStyleProvider)
    assert isinstance(default_provider, Provider)
    assert default_provider.name == "github_copilot"
    assert default_provider.base_url == "https://models.inference.ai.azure.com"

    local_provider = github_copilot.build("fake-token", f"{fake_server}/v1")
    result = local_provider.complete(_req("xhigh"))
    assert result.content == "ok"
    assert result.reasoning == "checked"
    assert SEEN[0]["path"] == "/v1/chat/completions"
    assert SEEN[0]["headers"]["Authorization"] == "Bearer fake-token"
    assert SEEN[0]["body"]["reasoning_effort"] == "high"


def test_kiro_adapter_selects_anthropic_or_openai_proxy(fake_server: str) -> None:
    assert kiro.NAME == "kiro"
    assert kiro.DEFAULT_BASE_URL == "https://api.anthropic.com"

    default_kiro = kiro.build("fake-kiro-key")
    assert isinstance(default_kiro, AnthropicProvider)
    assert isinstance(default_kiro, Provider)
    assert default_kiro.name == "kiro"

    anthropic_local = kiro.build("fake-kiro-key", fake_server)
    assert isinstance(anthropic_local, AnthropicProvider)
    assert anthropic_local.name == "kiro"
    res_anthropic = anthropic_local.complete(_req("high"))
    assert res_anthropic.content == "claude reply"
    assert res_anthropic.reasoning == "deliberate trace"
    assert SEEN[0]["path"] == "/v1/messages"

    proxy_kiro = kiro.build("fake-kiro-key", f"{fake_server}/v1")
    assert isinstance(proxy_kiro, OpenAIStyleProvider)
    assert proxy_kiro.name == "kiro"
    res_proxy = proxy_kiro.complete(_req("xhigh"))
    assert res_proxy.content == "ok"
    assert SEEN[1]["path"] == "/v1/chat/completions"
    assert SEEN[1]["body"]["reasoning_effort"] == "high"

    assert isinstance(kiro.build("k", "https://proxy.example.com/openai"), OpenAIStyleProvider)
    assert isinstance(kiro.build("k", "https://kiro.example.com"), OpenAIStyleProvider)
    assert isinstance(kiro.build("k", "https://anthropic.example.com"), AnthropicProvider)


@pytest.mark.parametrize(
    ("effort", "expected"),
    [("low", "low"), ("medium", "medium"), ("high", "high"), ("xhigh", "high"), (" XHIGH ", "high")],
)
def test_openai_style_reasoning_effort_mapping(fake_server: str, effort: str, expected: str) -> None:
    provider = openai.build("fake-key", f"{fake_server}/v1")
    provider.complete(_req(effort))
    assert SEEN[0]["body"]["reasoning_effort"] == expected


def test_openai_style_omits_reasoning_effort_when_unset(fake_server: str) -> None:
    provider = openai.build("fake-key", f"{fake_server}/v1")
    provider.complete(_req(None))
    assert "reasoning_effort" not in SEEN[0]["body"]


def test_gemini_reasoning_effort_thinking_config_and_extraction(fake_server: str) -> None:
    provider = GeminiProvider("fake-gem-key", fake_server)
    budgets: list[int] = []
    for effort in ("low", "medium", "high", "xhigh"):
        SEEN.clear()
        result = provider.complete(_req(effort))
        cfg = SEEN[0]["body"]["generationConfig"]
        budgets.append(cfg["thinkingConfig"]["thinkingBudget"])
        assert result.content == "visible answer"
        assert result.reasoning == "hidden thought"
    assert budgets == sorted(budgets) and len(set(budgets)) == 4

    SEEN.clear()
    plain = provider.complete(_req(None))
    assert "generationConfig" not in SEEN[0]["body"]
    assert plain.content == "visible answer"
    assert plain.reasoning == ""

    SEEN.clear()
    structured = provider.complete(_req("high", schema={"type": "OBJECT"}))
    assert "thinkingConfig" not in SEEN[0]["body"]["generationConfig"]
    assert structured.reasoning == ""

    chunks = list(provider.stream(_req("medium")))
    assert "".join(c.delta for c in chunks) == "gem answer"
    assert "".join(c.reasoning_delta for c in chunks) == "gem think"


def test_anthropic_reasoning_effort_thinking_and_extraction(fake_server: str) -> None:
    provider = AnthropicProvider("fake-ant-key", fake_server)

    for effort in ("high", "xhigh"):
        SEEN.clear()
        result = provider.complete(_req(effort, max_tokens=50))
        body = SEEN[0]["body"]
        assert body["thinking"]["type"] == "enabled"
        assert body["thinking"]["budget_tokens"] >= 1024
        assert body["max_tokens"] > body["thinking"]["budget_tokens"]
        assert result.content == "claude reply"
        assert result.reasoning == "deliberate trace"

    for effort in (None, "low", "medium"):
        SEEN.clear()
        result = provider.complete(_req(effort, max_tokens=50))
        assert "thinking" not in SEEN[0]["body"]
        assert result.content == "claude reply"
        assert result.reasoning == ""

    chunks = list(provider.stream(_req("high")))
    assert "".join(c.delta for c in chunks) == "final"
    assert "".join(c.reasoning_delta for c in chunks) == "step 1"

    with pytest.raises(WireError) as caught:
        provider.complete(_req("high", schema={"type": "object"}))
    assert caught.value.kind == "unsupported"


def test_factory_registers_providers_and_normalizes_aliases() -> None:
    assert "github_copilot" in factory.REMOTE_PROVIDERS
    assert "kiro" in factory.REMOTE_PROVIDERS
    assert Broker.supports("github_copilot")
    assert Broker.supports("kiro")

    cred = factory.ProviderCredential("fake-cred")
    for alias in ("github_copilot", "copilot", "github-copilot", " Copilot "):
        built = factory.build_remote(alias, cred)
        assert isinstance(built, OpenAIStyleProvider)
        assert built.name == "github_copilot"

    for alias in ("gemini", "GEMINI", "google", "google-gemini", "google_gemini"):
        built = factory.build_remote(alias, cred)
        assert isinstance(built, GeminiProvider)
        assert built.name == "gemini"

    kiro_default = factory.build_remote("kiro", cred)
    assert isinstance(kiro_default, AnthropicProvider)
    assert kiro_default.name == "kiro"

    kiro_proxy = factory.build_remote("kiro", factory.ProviderCredential("fake-cred", "https://proxy.example.com/v1"))
    assert isinstance(kiro_proxy, OpenAIStyleProvider)
    assert kiro_proxy.name == "kiro"

    assert factory.build_remote("unknown-provider", cred) is None


def test_registry_provider_constants() -> None:
    assert registry.PROVIDER_NVIDIA == "nvidia"
    assert registry.PROVIDER_OPENROUTER == "openrouter"
    assert registry.PROVIDER_OLLAMA == "ollama"
    assert registry.PROVIDER_OPENAI == "openai"
    assert registry.PROVIDER_ANTHROPIC == "anthropic"
    assert registry.PROVIDER_GEMINI == "gemini"
    assert registry.PROVIDER_GITHUB_COPILOT == "github_copilot"
    assert registry.PROVIDER_KIRO == "kiro"


def test_inference_complete_forwards_reasoning_effort_and_returns_reasoning(fake_server: str) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from router import ModelRouter
    from routers import inference

    reg = registry.ModelRegistry()
    reg.register(
        registry.ModelCapabilities(provider="github_copilot", model="gpt-4.1", locality="remote")
    )
    providers = {"github_copilot": github_copilot.build("fake-token", f"{fake_server}/v1")}
    rt = ModelRouter(providers, reg, {"chat": [registry.Route("github_copilot", "gpt-4.1")]})
    app = FastAPI()
    app.state.router = rt
    app.include_router(inference.router)
    client = TestClient(app)
    res = client.post(
        "/v1/complete",
        json={
            "role": "chat",
            "messages": [{"role": "user", "content": "reason carefully"}],
            "reasoning_effort": "xhigh",
            "preference": {"provider": "github_copilot", "model": "gpt-4.1"},
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["content"] == "ok"
    assert body["reasoning"] == "checked"
    assert SEEN[0]["body"]["reasoning_effort"] == "high"

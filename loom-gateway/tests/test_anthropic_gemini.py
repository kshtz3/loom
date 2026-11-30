"""Anthropic and Gemini adapters against a local fake HTTP server. No real API calls."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from providers.anthropic import AnthropicProvider
from providers.base import Provider
from providers.contracts import CompletionRequest, EmbeddingRequest, Message
from providers.gemini import GeminiProvider
from providers.wire_errors import WireError

SSE_ANTHROPIC = (
    'data: {"type":"message_start","message":{"usage":{"input_tokens":5}}}\n\n'
    'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Hel"}}\n\n'
    'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"lo"}}\n\n'
    'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":2}}\n\n'
)
SSE_GEMINI = (
    'data: {"candidates":[{"content":{"parts":[{"text":"Hel"}]}}]}\n\n'
    'data: {"candidates":[{"content":{"parts":[{"text":"lo"}]},"finishReason":"STOP"}],'
    '"usageMetadata":{"promptTokenCount":5,"candidatesTokenCount":2}}\n\n'
)


class _Fake(BaseHTTPRequestHandler):
    seen: list = []
    status = 200

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen.append((self.path, dict(self.headers), body))
        if type(self).status != 200:
            return self._send(type(self).status, "application/json", '{"error":"boom"}')
        path = self.path
        if path.startswith("/v1/messages"):
            if body.get("stream"):
                return self._send(200, "text/event-stream", SSE_ANTHROPIC)
            return self._send(200, "application/json", json.dumps({
                "model": body["model"], "content": [{"type": "text", "text": "Hello"}],
                "usage": {"input_tokens": 5, "output_tokens": 2}, "stop_reason": "end_turn"}))
        if "streamGenerateContent" in path:
            return self._send(200, "text/event-stream", SSE_GEMINI)
        if "batchEmbedContents" in path:
            return self._send(200, "application/json", json.dumps(
                {"embeddings": [{"values": [0.5, 1.0]} for _ in body["requests"]]}))
        return self._send(200, "application/json", json.dumps({
            "candidates": [{"content": {"parts": [{"text": "Hello"}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 2}}))

    def _send(self, status, ctype, text):
        data = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture()
def server():
    _Fake.seen = []
    _Fake.status = 200
    httpd = HTTPServer(("127.0.0.1", 0), _Fake)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def _req(model="m"):
    return CompletionRequest(model=model, messages=(Message("system", "be brief"), Message("user", "hi")),
                             max_tokens=50)


def test_anthropic_complete_maps_request_and_result(server):
    p = AnthropicProvider("k", server)
    result = p.complete(_req("claude-x"))
    assert (result.content, result.usage.prompt_tokens, result.usage.completion_tokens) == ("Hello", 5, 2)
    assert result.finish_reason == "end_turn"
    path, headers, body = _Fake.seen[0]
    assert headers["x-api-key"] == "k" and "anthropic-version" in headers
    assert body["system"] == "be brief" and body["messages"] == [{"role": "user", "content": "hi"}]
    assert body["max_tokens"] == 50


def test_anthropic_stream(server):
    chunks = list(AnthropicProvider("k", server).stream(_req()))
    assert "".join(c.delta for c in chunks) == "Hello"
    assert chunks[-1].finish_reason == "end_turn" and chunks[-1].usage.prompt_tokens == 5


def test_gemini_complete_maps_request_and_result(server):
    p = GeminiProvider("k", server)
    result = p.complete(CompletionRequest(model="gem", messages=(
        Message("system", "s"), Message("user", "hi"), Message("assistant", "yo")), response_schema={"type": "OBJECT"}))
    assert result.content == "Hello" and result.usage.completion_tokens == 2 and result.finish_reason == "STOP"
    path, headers, body = _Fake.seen[0]
    assert path == "/v1beta/models/gem:generateContent" and headers["x-goog-api-key"] == "k"
    assert body["systemInstruction"]["parts"][0]["text"] == "s"
    assert [c["role"] for c in body["contents"]] == ["user", "model"]
    assert body["generationConfig"]["responseMimeType"] == "application/json"


def test_gemini_stream_and_embed(server):
    p = GeminiProvider("k", server)
    chunks = list(p.stream(_req("gem")))
    assert "".join(c.delta for c in chunks) == "Hello"
    assert chunks[-1].finish_reason == "STOP" and chunks[-1].usage.completion_tokens == 2
    emb = p.embed(EmbeddingRequest(model="e", inputs=("a", "b")))
    assert emb.vectors == ((0.5, 1.0), (0.5, 1.0))


@pytest.mark.parametrize("cls", [AnthropicProvider, GeminiProvider])
@pytest.mark.parametrize("status,kind,retryable", [
    (429, "rate_limited", True), (503, "server_error", True), (401, "auth", False), (400, "bad_request", False)])
def test_errors_normalized(server, cls, status, kind, retryable):
    _Fake.status = status
    p = cls("k", server)
    with pytest.raises(WireError) as exc:
        p.complete(_req())
    assert (exc.value.kind, exc.value.retryable, exc.value.status) == (kind, retryable, status)
    with pytest.raises(WireError) as exc:
        list(p.stream(_req()))
    assert exc.value.kind == kind


@pytest.mark.parametrize("cls", [AnthropicProvider, GeminiProvider])
def test_unreachable_is_unavailable(cls):
    with pytest.raises(WireError) as exc:
        cls("k", "http://127.0.0.1:1").complete(_req())
    assert exc.value.kind == "unavailable" and exc.value.retryable


def test_anthropic_unsupported_features(server):
    p = AnthropicProvider("k", server)
    with pytest.raises(WireError) as exc:
        p.embed(EmbeddingRequest(model="m", inputs=("a",)))
    assert exc.value.kind == "unsupported"
    with pytest.raises(WireError):
        p.complete(CompletionRequest(model="m", messages=(Message("user", "x"),), response_schema={}))


@pytest.mark.parametrize("cls", [AnthropicProvider, GeminiProvider])
def test_protocol_and_unverified_capabilities(cls):
    p = cls("k", "http://127.0.0.1:1")
    assert isinstance(p, Provider)
    caps = p.capabilities("m")
    assert not caps.verified and caps.known_fields() == [] and caps.locality == "remote"

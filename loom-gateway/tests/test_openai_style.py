"""OpenAI-style adapters against a local fake HTTP server. No real provider is called."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from providers import nvidia, openai, openai_compatible, openrouter
from providers.base import Provider
from providers.contracts import CompletionRequest, EmbeddingRequest, Message
from providers.wire_errors import WireError

SEEN: list[dict] = []
MODE = {"value": "ok"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def _send(self, status: int, payload: bytes, content_type: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append({"path": self.path, "auth": self.headers.get("Authorization"),
                     "host": self.headers.get("Host"), "title": self.headers.get("X-Title"), "body": body})
        mode = MODE["value"]
        if mode in ("429", "500"):
            return self._send(int(mode), b'{"error":"nope"}')
        if mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.endswith("/embeddings"):
            rows = [{"index": 1, "embedding": [3, 4]}, {"index": 0, "embedding": [1, 2]}]
            return self._send(200, json.dumps({"model": "m", "data": rows}).encode())
        if body.get("stream"):
            return self._stream()
        reply = {"model": "m", "choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 3, "completion_tokens": 2}}
        self._send(200, json.dumps(reply).encode())

    def _stream(self) -> None:
        events = [{"choices": [{"delta": {"content": "he"}}]}, {"choices": [{"delta": {"content": "llo"}}]},
                  {"choices": [{"delta": {}, "finish_reason": "stop"}]},
                  {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}]
        text = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
        self._send(200, text.encode(), "text/event-stream")


@pytest.fixture(scope="module")
def base_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    server.shutdown()


@pytest.fixture(autouse=True)
def reset() -> None:
    SEEN.clear()
    MODE["value"] = "ok"


REQUEST = CompletionRequest(model="m", messages=(Message("user", "hi"),), max_tokens=10)


def test_every_vendor_module_builds_a_provider(base_url) -> None:
    providers = [nvidia.build("k", base_url), openai.build("k", base_url), openrouter.build("k", base_url),
                 openai_compatible.build(base_url, "k")]
    assert all(isinstance(p, Provider) for p in providers)
    assert [p.name for p in providers] == ["nvidia", "openai", "openrouter", "openai-compatible"]


def test_vendor_defaults() -> None:
    assert nvidia.build("k").base_url == "https://integrate.api.nvidia.com/v1"
    assert openai.build("k").base_url == "https://api.openai.com/v1"
    with pytest.raises(ValueError):
        openai_compatible.build("")


def test_complete_success(base_url) -> None:
    result = nvidia.build("secret", base_url).complete(REQUEST)
    assert (result.content, result.usage.prompt_tokens, result.usage.completion_tokens) == ("hello", 3, 2)
    assert result.finish_reason == "stop"
    assert SEEN[0]["path"] == "/v1/chat/completions" and SEEN[0]["auth"] == "Bearer secret"
    assert SEEN[0]["body"]["max_tokens"] == 10 and SEEN[0]["body"]["stream"] is False


def test_openrouter_sends_title_header(base_url) -> None:
    openrouter.build("k", base_url).complete(REQUEST)
    assert SEEN[0]["title"] == "Loom"


def test_embed_orders_by_index(base_url) -> None:
    result = openai.build("k", base_url).embed(EmbeddingRequest("m", ("a", "b")))
    assert result.vectors == ((1.0, 2.0), (3.0, 4.0))


def test_stream_chunks_and_usage(base_url) -> None:
    chunks = list(openai.build("k", base_url).stream(REQUEST))
    assert "".join(c.delta for c in chunks) == "hello"
    assert [c.finish_reason for c in chunks if c.finish_reason] == ["stop"]
    assert chunks[-1].usage is not None and chunks[-1].usage.completion_tokens == 2
    assert SEEN[0]["body"]["stream"] is True


@pytest.mark.parametrize("mode,kind,retryable", [("429", "rate_limited", True), ("500", "server_error", True)])
def test_http_failures_are_normalized(base_url, mode, kind, retryable) -> None:
    MODE["value"] = mode
    with pytest.raises(WireError) as caught:
        openai.build("k", base_url).complete(REQUEST)
    assert caught.value.kind == kind and caught.value.retryable is retryable
    with pytest.raises(WireError) as streamed:
        list(openai.build("k", base_url).stream(REQUEST))
    assert streamed.value.kind == kind


def test_redirect_is_not_followed(base_url) -> None:
    MODE["value"] = "redirect"
    with pytest.raises(WireError):
        openai.build("k", base_url).complete(REQUEST)
    assert len(SEEN) == 1


def test_unlisted_internal_host_is_blocked() -> None:
    provider = openai.build("k", "http://127.0.0.1:9/v1")
    provider._policy = type(provider._policy)()  # no allowlist entry
    with pytest.raises(WireError) as caught:
        provider.complete(REQUEST)
    assert caught.value.kind == "bad_request" and not caught.value.retryable


def test_metadata_address_is_blocked_even_when_listed() -> None:
    provider = openai_compatible.build("http://169.254.169.254/v1", "k")
    with pytest.raises(WireError) as caught:
        provider.complete(REQUEST)
    assert caught.value.kind == "bad_request"


def test_capabilities_stay_unknown(base_url) -> None:
    caps = nvidia.build("k", base_url).capabilities("nvidia/nemotron-3.5-super-vl-120b-a12b")
    assert caps.verified is False and caps.known_fields() == [] and caps.locality == "remote"

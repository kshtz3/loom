"""Ollama adapter against a local fake Ollama server, plus one optional test against the real host."""
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from loom_common.ssrf import SsrfBlocked
from providers.base import Provider
from providers.contracts import CompletionRequest, EmbeddingRequest, Message
from providers.ollama import ModelNotInstalled, OllamaError, OllamaProvider

SHOW = {"capabilities": ["completion", "tools"], "model_info": {"qwen2.context_length": 32768}}


class FakeOllama(BaseHTTPRequestHandler):
    seen: list[dict] = []
    mode = "ok"

    def log_message(self, *args) -> None:
        pass

    def _send(self, status: int, body: dict | bytes) -> None:
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        if self.path == "/api/tags":
            self._send(200, {"models": [{"name": "qwen2.5:7b"}, {"name": "qwen2.5:3b"}]})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.seen.append({"path": self.path, **payload})
        if FakeOllama.mode == "500":
            return self._send(500, {"error": "boom"})
        if payload.get("model") == "missing":
            return self._send(404, {"error": "model 'missing' not found"})
        handler = {"/api/chat": self._chat, "/api/embed": self._embed, "/api/show": lambda p: self._send(200, SHOW)}
        handler.get(self.path, lambda p: self._send(404, {"error": "no route"}))(payload)

    def _chat(self, payload: dict) -> None:
        if not payload["stream"]:
            return self._send(200, {"model": payload["model"], "message": {"role": "assistant", "content": "hello"},
                                    "done": True, "done_reason": "stop", "prompt_eval_count": 7, "eval_count": 2})
        lines = [{"message": {"content": "he"}, "done": False}, {"message": {"content": "llo"}, "done": False},
                 {"message": {"content": ""}, "done": True, "done_reason": "stop", "prompt_eval_count": 7,
                  "eval_count": 2}]
        self._send(200, ("\n".join(json.dumps(x) for x in lines) + "\n").encode())

    def _embed(self, payload: dict) -> None:
        self._send(200, {"model": payload["model"], "embeddings": [[0.5, 1.5] for _ in payload["input"]],
                         "prompt_eval_count": 3})


@pytest.fixture
def server():
    FakeOllama.seen, FakeOllama.mode = [], "ok"
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def _req(model: str = "qwen2.5:7b", **kw) -> CompletionRequest:
    return CompletionRequest(model=model, messages=(Message("user", "hi"),), **kw)


def test_satisfies_provider_protocol(server: str) -> None:
    assert isinstance(OllamaProvider(server), Provider)


def test_complete_maps_request_and_result(server: str) -> None:
    result = OllamaProvider(server).complete(_req(max_tokens=64, temperature=0.2, response_schema={"type": "object"}))
    assert (result.content, result.usage.prompt_tokens, result.usage.completion_tokens) == ("hello", 7, 2)
    sent = FakeOllama.seen[0]
    assert sent["keep_alive"] == "30m" and sent["options"] == {"num_predict": 64, "temperature": 0.2}
    assert sent["format"] == {"type": "object"} and sent["messages"] == [{"role": "user", "content": "hi"}]


def test_stream_yields_deltas_then_final_usage(server: str) -> None:
    chunks = list(OllamaProvider(server).stream(_req()))
    assert "".join(c.delta for c in chunks) == "hello"
    assert chunks[-1].finish_reason == "stop" and chunks[-1].usage.completion_tokens == 2


def test_embed(server: str) -> None:
    result = OllamaProvider(server).embed(EmbeddingRequest("nomic", ("a", "b")))
    assert result.vectors == ((0.5, 1.5), (0.5, 1.5)) and result.usage.prompt_tokens == 3


def test_discovery_lists_installed_models(server: str) -> None:
    provider = OllamaProvider(server)
    assert provider.list_models() == ["qwen2.5:3b", "qwen2.5:7b"] and provider.is_healthy()


def test_capabilities_are_verified_from_show(server: str) -> None:
    caps = OllamaProvider(server).capabilities("qwen2.5:7b")
    assert (caps.verified, caps.context_window, caps.tools, caps.vision) == (True, 32768, "yes", "no")
    assert caps.locality == "local" and caps.input_price_per_mtok is None


def test_missing_model_is_not_retryable(server: str) -> None:
    with pytest.raises(ModelNotInstalled) as err:
        OllamaProvider(server).complete(_req("missing"))
    assert err.value.retryable is False


def test_server_error_is_retryable(server: str) -> None:
    FakeOllama.mode = "500"
    with pytest.raises(OllamaError) as err:
        OllamaProvider(server).complete(_req())
    assert err.value.retryable is True and err.value.upstream_status == 500


def test_unreachable_server_is_retryable_and_unverified() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    provider = OllamaProvider(url, connect_timeout=1.0)
    with pytest.raises(OllamaError) as err:
        provider.complete(_req())
    assert err.value.retryable is True
    assert provider.is_healthy() is False and provider.capabilities("x").verified is False


def test_metadata_address_is_blocked() -> None:
    with pytest.raises(SsrfBlocked):
        OllamaProvider("http://169.254.169.254:80").list_models()


def _host_ollama() -> OllamaProvider | None:
    provider = OllamaProvider("http://host.docker.internal:11434", connect_timeout=2.0, discovery_timeout=5.0)
    try:
        return provider if provider.is_healthy() else None
    except Exception:
        return None


def test_real_host_ollama_discovery_and_completion() -> None:
    provider = _host_ollama()
    if provider is None:
        pytest.skip("host Ollama is not reachable")
    models = provider.list_models()
    assert models
    model = "qwen2.5:3b" if "qwen2.5:3b" in models else models[0]
    result = provider.complete(_req(model, max_tokens=8, temperature=0))
    assert result.content

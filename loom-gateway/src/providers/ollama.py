"""Ollama adapter: local open-source models with no external provider (Requirements 19.3, 19.4, 19.7).

Every request is checked with the loom_common SSRF guard. The configured Ollama host is allowed through the
endpoint allowlist (for example host.docker.internal:11434, which resolves to a private address), the request
connects to the validated address only, and redirects are never followed.

Timeouts suit a low-power integrated GPU: connecting fails fast, while reading waits long because the first
call has to load the model into memory. `keep_alive` keeps the model resident between calls.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx

from loom_common.ssrf import SsrfPolicy, Target, policy_for_endpoints, validate_target
from providers.contracts import (
    CompletionChunk, CompletionRequest, CompletionResult, EmbeddingRequest, EmbeddingResult, ModelCapabilities,
    Usage,
)
from providers.wire_errors import ProviderError

PROVIDER_NAME = "ollama"
DEFAULT_URL = "http://host.docker.internal:11434"
DEFAULT_KEEP_ALIVE = "30m"
CONNECT_TIMEOUT = 5.0
READ_TIMEOUT = 600.0
DISCOVERY_TIMEOUT = 15.0
MAX_RESPONSE_BYTES = 32 * 1024 * 1024


def _kind_for(retryable: bool, status: int | None) -> str:
    if status == 429:
        return "rate_limited"
    if status == 408:
        return "timeout"
    if status is not None and status >= 500:
        return "server_error"
    return "unavailable" if retryable else "bad_request"


class OllamaError(ProviderError):
    """Normalized failure of the local model server. Same type family as WireError, so the router treats both alike."""

    def __init__(self, message: str, retryable: bool, status: int | None = None, kind: str | None = None) -> None:
        super().__init__(PROVIDER_NAME, kind or _kind_for(retryable, status), message, status, retryable)


class ModelNotInstalled(OllamaError):
    """The named model is not installed on the Ollama host. Retrying cannot help."""

    status_code = 404
    code = "model_not_found"

    def __init__(self, message: str, retryable: bool = False, status: int | None = None) -> None:
        super().__init__(message, retryable, status, kind="unsupported")


def _run_sync(coro: Any) -> Any:
    """Run a coroutine from sync code, also when the calling thread already has a running loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _usage(body: dict[str, Any]) -> Usage:
    return Usage(int(body.get("prompt_eval_count") or 0), int(body.get("eval_count") or 0))


def _error_text(raw: bytes) -> str:
    try:
        value = json.loads(raw).get("error", "")
    except (ValueError, AttributeError):
        value = ""
    return str(value)[:300]


def _raise_for_status(status: int, raw: bytes) -> None:
    if status < 400:
        return
    detail = _error_text(raw)
    if status == 404 and "not found" in detail.lower():
        raise ModelNotInstalled(f"Ollama model not installed: {detail}", retryable=False, status=status)
    retryable = status >= 500 or status in (408, 429)
    raise OllamaError(f"Ollama returned HTTP {status}: {detail}".rstrip(": "), retryable, status)


class OllamaProvider:
    """Provider implementation for an Ollama server."""

    name = PROVIDER_NAME

    def __init__(self, base_url: str = DEFAULT_URL, *, keep_alive: str = DEFAULT_KEEP_ALIVE,
                 connect_timeout: float = CONNECT_TIMEOUT, read_timeout: float = READ_TIMEOUT,
                 discovery_timeout: float = DISCOVERY_TIMEOUT, policy: SsrfPolicy | None = None) -> None:
        self._base = base_url.rstrip("/")
        self._keep_alive = keep_alive
        self._timeout = httpx.Timeout(read_timeout, connect=connect_timeout)
        self._discovery_timeout = httpx.Timeout(discovery_timeout, connect=connect_timeout)
        self._policy = policy or policy_for_endpoints(self._base)

    # transport

    def _target(self, path: str) -> Target:
        return _run_sync(validate_target(self._base + path, self._policy))

    def _open(self, client: httpx.Client, method: str, path: str, payload: dict[str, Any] | None,
              timeout: httpx.Timeout) -> httpx.Response:
        """Send to a validated address and return the open streaming response."""
        target = self._target(path)
        host = f"[{target.host}]" if ":" in target.host else target.host
        failure: Exception | None = None
        for address in target.addresses:
            request = client.build_request(
                method, target.url.copy_with(host=str(address)), timeout=timeout,
                json=payload, headers={"Host": f"{host}:{target.port}"})
            try:
                return client.send(request, stream=True)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                failure = exc
        raise OllamaError(f"Could not connect to Ollama at {self._base}", True) from failure

    def _request_json(self, method: str, path: str, payload: dict[str, Any] | None = None,
                      timeout: httpx.Timeout | None = None) -> dict[str, Any]:
        try:
            with httpx.Client(follow_redirects=False, trust_env=False) as client:
                response = self._open(client, method, path, payload, timeout or self._timeout)
                try:
                    raw = b"".join(self._capped(response))
                    _raise_for_status(response.status_code, raw)
                finally:
                    response.close()
        except httpx.TimeoutException:
            raise OllamaError("Ollama timed out", True, kind="timeout") from None
        except httpx.HTTPError as exc:
            raise OllamaError(f"Ollama request failed: {type(exc).__name__}", True) from None
        return self._decode(raw)

    @staticmethod
    def _capped(response: httpx.Response) -> Iterator[bytes]:
        total = 0
        for chunk in response.iter_bytes():
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES:
                raise OllamaError("Ollama response is too large", False)
            yield chunk

    @staticmethod
    def _decode(raw: bytes) -> dict[str, Any]:
        try:
            body = json.loads(raw)
        except ValueError:
            raise OllamaError("Ollama returned a response that is not JSON", False) from None
        if not isinstance(body, dict):
            raise OllamaError("Ollama returned an unexpected response", False)
        return body

    # payloads

    def _chat_payload(self, request: CompletionRequest, stream: bool) -> dict[str, Any]:
        options: dict[str, Any] = {}
        if request.max_tokens is not None:
            options["num_predict"] = request.max_tokens
        if request.temperature is not None:
            options["temperature"] = request.temperature
        payload: dict[str, Any] = {
            "model": request.model, "stream": stream, "keep_alive": self._keep_alive,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
        }
        if options:
            payload["options"] = options
        if request.response_schema is not None:
            payload["format"] = request.response_schema
        if request.tools:
            payload["tools"] = list(request.tools)
        return payload

    # Provider protocol

    def complete(self, request: CompletionRequest) -> CompletionResult:
        body = self._request_json("POST", "/api/chat", self._chat_payload(request, False))
        if body.get("error"):
            raise OllamaError(f"Ollama failed: {str(body['error'])[:300]}", False)
        message = body.get("message") or {}
        return CompletionResult(model=str(body.get("model", request.model)), content=str(message.get("content", "")),
                                usage=_usage(body), finish_reason=str(body.get("done_reason") or "stop"))

    def stream(self, request: CompletionRequest) -> Iterator[CompletionChunk]:
        try:
            with httpx.Client(follow_redirects=False, trust_env=False) as client:
                response = self._open(client, "POST", "/api/chat", self._chat_payload(request, True), self._timeout)
                try:
                    if response.status_code >= 400:
                        response.read()
                        _raise_for_status(response.status_code, response.content)
                    yield from self._chunks(response)
                finally:
                    response.close()
        except httpx.TimeoutException:
            raise OllamaError("Ollama timed out", True, kind="timeout") from None
        except httpx.HTTPError as exc:
            raise OllamaError(f"Ollama stream failed: {type(exc).__name__}", True) from None

    def _chunks(self, response: httpx.Response) -> Iterator[CompletionChunk]:
        for line in response.iter_lines():
            if not line.strip():
                continue
            body = self._decode(line.encode())
            if body.get("error"):
                raise OllamaError(f"Ollama failed: {str(body['error'])[:300]}", False)
            delta = str((body.get("message") or {}).get("content", ""))
            if body.get("done"):
                yield CompletionChunk(delta, str(body.get("done_reason") or "stop"), _usage(body))
                return
            if delta:
                yield CompletionChunk(delta)
        raise OllamaError("Ollama stream ended before completion", True)

    def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        payload = {"model": request.model, "input": list(request.inputs), "keep_alive": self._keep_alive}
        body = self._request_json("POST", "/api/embed", payload)
        vectors = tuple(tuple(float(x) for x in vec) for vec in body.get("embeddings", []))
        if len(vectors) != len(request.inputs):
            raise OllamaError("Ollama returned the wrong number of embeddings", False)
        return EmbeddingResult(model=str(body.get("model", request.model)), vectors=vectors,
                               usage=Usage(int(body.get("prompt_eval_count") or 0), 0))

    def capabilities(self, model: str) -> ModelCapabilities:
        """Verified facts from /api/show, or an all-unknown record when the model cannot be inspected."""
        try:
            body = self._request_json("POST", "/api/show", {"model": model}, self._discovery_timeout)
        except OllamaError:
            return ModelCapabilities(provider=PROVIDER_NAME, model=model, locality="local")
        flags = body.get("capabilities")
        known = isinstance(flags, list)
        def support(name: str) -> str:
            return ("yes" if name in flags else "no") if known else "unknown"
        return ModelCapabilities(
            provider=PROVIDER_NAME, model=model, locality="local", verified=True,
            context_window=_context_length(body.get("model_info")),
            tools=support("tools"), vision=support("vision"))  # type: ignore[arg-type]

    # discovery

    def list_models(self) -> list[str]:
        """Names of installed models from /api/tags. Empty when none are installed."""
        body = self._request_json("GET", "/api/tags", None, self._discovery_timeout)
        names = [str(item.get("name") or item.get("model")) for item in body.get("models", []) if isinstance(item, dict)]
        return sorted(name for name in names if name and name != "None")

    def is_healthy(self) -> bool:
        """True when the server answers /api/tags."""
        try:
            self.list_models()
        except OllamaError:
            return False
        return True


def _context_length(info: Any) -> int | None:
    if not isinstance(info, dict):
        return None
    for key, value in info.items():
        if key.endswith(".context_length") and isinstance(value, int) and value > 0:
            return value
    return None

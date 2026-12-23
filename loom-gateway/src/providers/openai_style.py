"""One adapter for every OpenAI-style chat API (OpenAI, OpenRouter, NVIDIA, generic compatible endpoints).

Each vendor module only supplies a name, a default base URL and optional extra headers. Every outbound call
resolves and validates the destination with the shared SSRF guard, then connects to the validated address with
the original Host header and TLS server name. Redirects are not followed. The endpoint must be named in the
allowlist, which is built from configuration, so a listed local endpoint (for example a vLLM server) can be used.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx

from loom_common.errors import LoomError
from loom_common.ssrf import SsrfPolicy, Target, policy_for_endpoints, validate_target
from providers.contracts import (
    CompletionChunk, CompletionRequest, CompletionResult, EmbeddingRequest, EmbeddingResult, Locality,
    ModelCapabilities, Usage,
)
from providers.wire_errors import WireError, raise_for_response, transport_error

MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_STREAM_BYTES = 32 * 1024 * 1024


def _resolve(raw_url: str, policy: SsrfPolicy) -> Target:
    """Run the async SSRF validation from sync code, also when a loop is already running in this thread."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(validate_target(raw_url, policy))
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, validate_target(raw_url, policy)).result()


def _usage(raw: Mapping[str, Any] | None) -> Usage:
    raw = raw or {}
    return Usage(int(raw.get("prompt_tokens") or 0), int(raw.get("completion_tokens") or 0))


def _openai_reasoning_effort(value: str | None) -> str | None:
    """Normalize reasoning_effort for OpenAI-compatible chat payloads."""
    if value is None:
        return None
    normalized = value.strip().lower()
    if not normalized:
        return None
    if normalized == "xhigh":
        return "high"
    return normalized


def _extract_reasoning(obj: Mapping[str, Any] | None) -> str:
    """Extract reasoning text from NVIDIA NIM (`reasoning_content`) or OpenRouter (`reasoning`) payloads."""
    if not isinstance(obj, Mapping):
        return ""
    for key in ("reasoning_content", "reasoning"):
        raw = obj.get(key)
        if isinstance(raw, str) and raw:
            return raw
        if isinstance(raw, list):
            parts = [str(item.get("text") or item.get("content") or "")
                     for item in raw if isinstance(item, Mapping)]
            joined = "".join(parts)
            if joined:
                return joined
    return ""


class OpenAIStyleProvider:
    """Provider protocol implementation for `/chat/completions` and `/embeddings` style endpoints."""

    def __init__(self, name: str, base_url: str, api_key: str = "", *, locality: Locality = "remote",
                 extra_headers: Mapping[str, str] | None = None, timeout: float = 120.0,
                 connect_timeout: float = 5.0, allowed_hosts: tuple[str, ...] = ()) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._locality: Locality = locality
        self._extra_headers = dict(extra_headers or {})
        self._timeout = httpx.Timeout(timeout, connect=connect_timeout)
        self._policy = policy_for_endpoints(self.base_url, extra_hosts=allowed_hosts)

    def capabilities(self, model: str) -> ModelCapabilities:
        """Nothing is claimed until verified, so every value stays unknown."""
        return ModelCapabilities(provider=self.name, model=model, locality=self._locality)

    def complete(self, request: CompletionRequest) -> CompletionResult:
        body = self._chat_body(request, stream=False)
        data = self._post_json("/chat/completions", body)
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        return CompletionResult(model=str(data.get("model") or request.model),
                                content=message.get("content") or "", usage=_usage(data.get("usage")),
                                finish_reason=choice.get("finish_reason") or "",
                                reasoning=_extract_reasoning(message))

    def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        data = self._post_json("/embeddings", {"model": request.model, "input": list(request.inputs)})
        rows = sorted(data.get("data") or [], key=lambda item: item.get("index", 0))
        vectors = tuple(tuple(float(x) for x in row.get("embedding") or ()) for row in rows)
        return EmbeddingResult(model=str(data.get("model") or request.model), vectors=vectors,
                               usage=_usage(data.get("usage")))

    def stream(self, request: CompletionRequest) -> Iterator[CompletionChunk]:
        body = self._chat_body(request, stream=True)
        target, headers = self._prepare("/chat/completions", accept="text/event-stream")
        try:
            with self._client() as client:
                send = self._build(client, target, headers, body)
                response = client.send(send, stream=True)
                try:
                    self._check(response)
                    yield from self._chunks(response)
                finally:
                    response.close()
        except httpx.HTTPError as exc:
            raise transport_error(self.name, exc) from None

    def _check(self, response: httpx.Response) -> None:
        if 300 <= response.status_code < 400:
            raise WireError(self.name, "bad_request", "redirects are not followed", response.status_code)
        raise_for_response(self.name, response)

    def _chunks(self, response: httpx.Response) -> Iterator[CompletionChunk]:
        total = 0
        for line in response.iter_lines():
            total += len(line)
            if total > MAX_STREAM_BYTES:
                raise WireError(self.name, "server_error", "stream is larger than the allowed size")
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                return
            chunk = self._parse_chunk(payload)
            if chunk is not None:
                yield chunk

    def _parse_chunk(self, payload: str) -> CompletionChunk | None:
        try:
            data = json.loads(payload)
        except ValueError:
            raise WireError(self.name, "server_error", "malformed stream event") from None
        choices = data.get("choices") or []
        choice = choices[0] if choices else {}
        delta_obj = choice.get("delta") or {}
        delta = delta_obj.get("content") or ""
        reasoning_delta = _extract_reasoning(delta_obj)
        finish = choice.get("finish_reason")
        usage = _usage(data["usage"]) if data.get("usage") else None
        if not delta and not reasoning_delta and finish is None and usage is None:
            return None
        return CompletionChunk(delta=delta, finish_reason=finish, usage=usage, reasoning_delta=reasoning_delta)

    def _chat_body(self, request: CompletionRequest, stream: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": request.model, "stream": stream,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
        }
        if stream:
            body["stream_options"] = {"include_usage": True}
        if request.max_tokens is not None:
            body["max_tokens"] = request.max_tokens
        if request.temperature is not None:
            body["temperature"] = request.temperature
        if request.response_schema is not None:
            body["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "response", "schema": request.response_schema}}
        if request.tools:
            body["tools"] = list(request.tools)
        effort = _openai_reasoning_effort(request.reasoning_effort)
        if effort is not None:
            body["reasoning_effort"] = effort
        return body

    def _prepare(self, path: str, *, accept: str = "application/json") -> tuple[Target, dict[str, str]]:
        try:
            target = _resolve(self.base_url + path, self._policy)
        except LoomError as exc:
            kind = "unavailable" if exc.retryable else "bad_request"
            raise WireError(self.name, kind, exc.message) from None
        headers = {"Content-Type": "application/json", "Accept": accept, **self._extra_headers}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return target, headers

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=self._timeout, follow_redirects=False, trust_env=False)

    @staticmethod
    def _build(client: httpx.Client, target: Target, headers: dict[str, str], body: dict[str, Any]) -> httpx.Request:
        address = target.addresses[0]
        host = f"[{target.host}]" if ":" in target.host else target.host
        default_port = 443 if target.url.scheme == "https" else 80
        header_host = host if target.port == default_port else f"{host}:{target.port}"
        literal = str(address) == target.host
        return client.build_request(
            "POST", target.url.copy_with(host=str(address)), content=json.dumps(body).encode(),
            headers={**headers, "Host": header_host},
            extensions={} if literal else {"sni_hostname": target.host})

    def _post_json(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        target, headers = self._prepare(path)
        try:
            with self._client() as client:
                response = client.send(self._build(client, target, headers, body), stream=True)
                try:
                    self._check(response)
                    return self._read_json(response)
                finally:
                    response.close()
        except httpx.HTTPError as exc:
            raise transport_error(self.name, exc) from None

    def _read_json(self, response: httpx.Response) -> dict[str, Any]:
        chunks, total = [], 0
        for chunk in response.iter_bytes():
            total += len(chunk)
            if total > MAX_BODY_BYTES:
                raise WireError(self.name, "server_error", "response is larger than the allowed size")
            chunks.append(chunk)
        try:
            data = json.loads(b"".join(chunks))
        except ValueError:
            raise WireError(self.name, "server_error", "response is not valid JSON") from None
        if not isinstance(data, dict):
            raise WireError(self.name, "server_error", "unexpected response shape")
        return data

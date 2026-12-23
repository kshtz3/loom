"""Anthropic Messages API adapter over direct HTTP."""
from __future__ import annotations

import json
from collections.abc import Iterator

from typing import Any

import httpx

from providers.contracts import (
    CompletionChunk, CompletionRequest, CompletionResult, EmbeddingRequest, EmbeddingResult, ModelCapabilities, Usage,
)
from providers.wire_errors import WireError, raise_for_response, transport_error

API_VERSION = "2023-06-01"
DEFAULT_MAX_TOKENS = 1024
_THINKING_BUDGETS: dict[str, int] = {
    "high": 4096,
    "xhigh": 8192,
}


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.anthropic.com",
        timeout: float = 60.0,
        *,
        name: str = "anthropic",
    ) -> None:
        self.name = name
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"), timeout=timeout,
            headers={"x-api-key": api_key, "anthropic-version": API_VERSION, "content-type": "application/json"},
        )

    def close(self) -> None:
        self._client.close()

    def _body(self, request: CompletionRequest, stream: bool) -> dict[str, Any]:
        if request.response_schema is not None:
            raise WireError(self.name, "unsupported", "response_schema is not supported by this adapter")
        system = "\n\n".join(m.content for m in request.messages if m.role == "system")
        body: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens or DEFAULT_MAX_TOKENS,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages if m.role != "system"],
        }
        if system:
            body["system"] = system
        if request.temperature is not None:
            body["temperature"] = request.temperature
        if request.tools:
            body["tools"] = list(request.tools)
        effort = (request.reasoning_effort or "").strip().lower()
        if effort in _THINKING_BUDGETS and request.response_schema is None:
            budget = _THINKING_BUDGETS[effort]
            if body["max_tokens"] <= budget:
                body["max_tokens"] = budget + DEFAULT_MAX_TOKENS
            body["thinking"] = {"type": "enabled", "budget_tokens": budget}
        if stream:
            body["stream"] = True
        return body

    def complete(self, request: CompletionRequest) -> CompletionResult:
        body = self._body(request, False)
        try:
            response = self._client.post("/v1/messages", json=body)
        except httpx.HTTPError as exc:
            raise transport_error(self.name, exc) from exc
        raise_for_response(self.name, response)
        data = response.json()
        blocks = data.get("content", [])
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        reasoning = "".join(
            (b.get("thinking") or b.get("text") or "")
            for b in blocks
            if b.get("type") == "thinking"
        )
        usage = data.get("usage") or {}
        return CompletionResult(
            model=data.get("model", request.model), content=text,
            usage=Usage(usage.get("input_tokens", 0), usage.get("output_tokens", 0)),
            finish_reason=data.get("stop_reason") or "",
            reasoning=reasoning,
        )

    def stream(self, request: CompletionRequest) -> Iterator[CompletionChunk]:
        body = self._body(request, True)
        prompt_tokens = 0
        try:
            with self._client.stream("POST", "/v1/messages", json=body) as response:
                raise_for_response(self.name, response)
                for line in response.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    event = json.loads(line[5:].strip())
                    kind = event.get("type")
                    if kind == "message_start":
                        prompt_tokens = (event.get("message", {}).get("usage") or {}).get("input_tokens", 0)
                    elif kind == "content_block_delta":
                        delta = event.get("delta", {})
                        delta_type = delta.get("type")
                        if delta_type == "text_delta":
                            yield CompletionChunk(delta=delta.get("text", ""))
                        elif delta_type == "thinking_delta":
                            yield CompletionChunk(
                                delta="",
                                reasoning_delta=delta.get("thinking") or delta.get("text") or "",
                            )
                    elif kind == "message_delta":
                        out = (event.get("usage") or {}).get("output_tokens", 0)
                        yield CompletionChunk(
                            delta="", finish_reason=event.get("delta", {}).get("stop_reason") or "stop",
                            usage=Usage(prompt_tokens, out),
                        )
                    elif kind == "error":
                        raise WireError(self.name, "server_error", str(event.get("error", {}).get("message", "")))
        except httpx.HTTPError as exc:
            raise transport_error(self.name, exc) from exc

    def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        raise WireError(self.name, "unsupported", "Anthropic offers no embeddings endpoint")

    def capabilities(self, model: str) -> ModelCapabilities:
        """Nothing is claimed until verified, so every value stays unknown."""
        return ModelCapabilities(provider=self.name, model=model, locality="remote")

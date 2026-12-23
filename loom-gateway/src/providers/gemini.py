"""Google Gemini (Generative Language API) adapter over direct HTTP."""
from __future__ import annotations

import json
from collections.abc import Iterator

from typing import Any

import httpx

from providers.contracts import (
    CompletionChunk, CompletionRequest, CompletionResult, EmbeddingRequest, EmbeddingResult, ModelCapabilities, Usage,
)
from providers.wire_errors import WireError, raise_for_response, transport_error

_THINKING_BUDGETS: dict[str, int] = {
    "low": 1024,
    "medium": 4096,
    "high": 16384,
    "xhigh": 24576,
}


def _usage(meta: dict[str, Any] | None) -> Usage:
    meta = meta or {}
    return Usage(meta.get("promptTokenCount", 0), meta.get("candidatesTokenCount", 0))


def _text(candidate: dict[str, Any]) -> str:
    parts = (candidate.get("content") or {}).get("parts", [])
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def _reasoning(candidate: dict[str, Any]) -> str:
    parts = (candidate.get("content") or {}).get("parts", [])
    return "".join(p.get("text", "") for p in parts if p.get("thought") is True)


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, base_url: str = "https://generativelanguage.googleapis.com",
                 timeout: float = 60.0) -> None:
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"), timeout=timeout,
            headers={"x-goog-api-key": api_key, "content-type": "application/json"},
        )

    def close(self) -> None:
        self._client.close()

    def _body(self, request: CompletionRequest) -> dict[str, Any]:
        if request.tools:
            raise WireError(self.name, "unsupported", "tool declarations are not supported by this adapter")
        system = "\n\n".join(m.content for m in request.messages if m.role == "system")
        contents = [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in request.messages if m.role != "system"
        ]
        body: dict[str, Any] = {"contents": contents}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        config: dict[str, Any] = {}
        if request.max_tokens is not None:
            config["maxOutputTokens"] = request.max_tokens
        if request.temperature is not None:
            config["temperature"] = request.temperature
        if request.response_schema is not None:
            config["responseMimeType"] = "application/json"
            config["responseSchema"] = request.response_schema
        effort = (request.reasoning_effort or "").strip().lower()
        if effort in _THINKING_BUDGETS and request.response_schema is None:
            config["thinkingConfig"] = {"thinkingBudget": _THINKING_BUDGETS[effort]}
        if config:
            body["generationConfig"] = config
        return body

    def complete(self, request: CompletionRequest) -> CompletionResult:
        body = self._body(request)
        try:
            response = self._client.post(f"/v1beta/models/{request.model}:generateContent", json=body)
        except httpx.HTTPError as exc:
            raise transport_error(self.name, exc) from exc
        raise_for_response(self.name, response)
        data = response.json()
        candidates = data.get("candidates") or []
        first = candidates[0] if candidates else {}
        return CompletionResult(
            model=data.get("modelVersion", request.model), content=_text(first),
            usage=_usage(data.get("usageMetadata")), finish_reason=first.get("finishReason", ""),
            reasoning=_reasoning(first),
        )

    def stream(self, request: CompletionRequest) -> Iterator[CompletionChunk]:
        body = self._body(request)
        path = f"/v1beta/models/{request.model}:streamGenerateContent"
        try:
            with self._client.stream("POST", path, params={"alt": "sse"}, json=body) as response:
                raise_for_response(self.name, response)
                for line in response.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = json.loads(line[5:].strip())
                    candidates = data.get("candidates") or []
                    first = candidates[0] if candidates else {}
                    finish = first.get("finishReason")
                    yield CompletionChunk(
                        delta=_text(first), finish_reason=finish,
                        usage=_usage(data.get("usageMetadata")) if finish else None,
                        reasoning_delta=_reasoning(first),
                    )
        except httpx.HTTPError as exc:
            raise transport_error(self.name, exc) from exc

    def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        model_ref = f"models/{request.model}"
        body = {"requests": [
            {"model": model_ref, "content": {"parts": [{"text": t}]}} for t in request.inputs
        ]}
        try:
            response = self._client.post(f"/v1beta/{model_ref}:batchEmbedContents", json=body)
        except httpx.HTTPError as exc:
            raise transport_error(self.name, exc) from exc
        raise_for_response(self.name, response)
        vectors = tuple(tuple(float(v) for v in e.get("values", [])) for e in response.json().get("embeddings", []))
        return EmbeddingResult(model=request.model, vectors=vectors)

    def capabilities(self, model: str) -> ModelCapabilities:
        """Nothing is claimed until verified, so every value stays unknown."""
        return ModelCapabilities(provider=self.name, model=model, locality="remote")

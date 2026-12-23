"""Model calls: completion, server-sent streaming and embeddings, all through the model router."""
from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from loom_common.errors import LoomError, error_envelope
from pydantic import BaseModel, Field
from providers.contracts import (
    CompletionChunk, CompletionRequest, EmbeddingRequest, Message, Usage,
)
from broker import CallContext
from registry import ROLE_ORCHESTRATOR, Route
from router import Attempt, ModelRouter, RoutedStream

router = APIRouter(prefix="/v1", tags=["inference"])


class PreferenceBody(BaseModel):
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)


class MessageBody(BaseModel):
    role: str = Field(min_length=1)
    content: str


class CallBody(BaseModel):
    """Attribution of a call. A project selects the credential pool; without one only local models serve."""

    project_id: str | None = Field(default=None, max_length=64)
    mission_id: str | None = Field(default=None, max_length=32)
    task_id: str | None = Field(default=None, max_length=32)
    attempt_id: str | None = Field(default=None, max_length=32)
    agent_id: str | None = Field(default=None, max_length=64)
    parent_agent_ids: list[str] = Field(default_factory=list, max_length=8)


class CompleteBody(CallBody):
    role: str = Field(default=ROLE_ORCHESTRATOR, min_length=1, max_length=64)
    messages: list[MessageBody] = Field(min_length=1)
    max_tokens: int | None = Field(default=None, gt=0)
    temperature: float | None = Field(default=None, ge=0)
    reasoning_effort: str | None = Field(default=None, max_length=16)
    response_schema: dict[str, Any] | None = None
    tools: list[dict[str, Any]] = Field(default_factory=list)
    preference: PreferenceBody | None = None


class EmbedBody(CallBody):
    inputs: list[str] = Field(min_length=1)
    preference: PreferenceBody | None = None


def _router(request: Request) -> ModelRouter:
    return request.app.state.router


def _preference(body: PreferenceBody | None) -> Route | None:
    return None if body is None else Route(body.provider, body.model)


def _context(body: CallBody) -> CallContext:
    return CallContext(body.project_id, body.mission_id, body.task_id, body.attempt_id, body.agent_id,
                       tuple(body.parent_agent_ids))


def _completion_request(body: CompleteBody) -> CompletionRequest:
    return CompletionRequest(
        model="", messages=tuple(Message(m.role, m.content) for m in body.messages), max_tokens=body.max_tokens,
        temperature=body.temperature, reasoning_effort=body.reasoning_effort,
        response_schema=body.response_schema, tools=tuple(body.tools))


def _usage(usage: Usage | None) -> dict | None:
    if usage is None:
        return None
    return {"prompt_tokens": usage.prompt_tokens, "completion_tokens": usage.completion_tokens}


def _route_json(route: Route, fallback: bool, attempts: tuple[Attempt, ...]) -> dict:
    return {"provider": route.provider, "model": route.model, "fallback": fallback,
            "skipped_or_failed": [{"provider": a.provider, "model": a.model, "outcome": a.outcome}
                                  for a in attempts]}


@router.post("/complete", summary="Complete a chat through the model router", response_model=dict)
def complete(body: CompleteBody, request: Request) -> dict:
    routed = _router(request).complete(body.role, _completion_request(body), _preference(body.preference),
                                     _context(body))
    result = routed.result
    payload: dict[str, Any] = {
        "content": result.content,
        "model": result.model,
        "finish_reason": result.finish_reason,
        "usage": _usage(result.usage),
        "latency_ms": routed.latency_ms,
        "route": _route_json(routed.route, routed.fallback, routed.attempts),
    }
    if result.reasoning:
        payload["reasoning"] = result.reasoning
    return payload


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def _chunk_json(chunk: CompletionChunk) -> dict:
    payload: dict[str, Any] = {
        "type": "chunk",
        "delta": chunk.delta,
        "finish_reason": chunk.finish_reason,
        "usage": _usage(chunk.usage),
    }
    if chunk.reasoning_delta:
        payload["reasoning_delta"] = chunk.reasoning_delta
    return payload


def _events(stream: RoutedStream) -> Iterator[str]:
    yield _sse({"type": "route", **_route_json(stream.route, stream.fallback, stream.attempts)})
    final_usage: Usage | None = None
    reasoning_parts: list[str] = []
    try:
        for chunk in stream:
            if chunk.usage is not None:
                final_usage = chunk.usage
            if chunk.reasoning_delta:
                reasoning_parts.append(chunk.reasoning_delta)
            if chunk.delta or chunk.reasoning_delta or chunk.finish_reason is not None or chunk.usage is not None:
                yield _sse(_chunk_json(chunk))
    except LoomError as exc:
        yield _sse({"type": "error", **error_envelope(exc.code, exc.message, None, exc.retryable)["error"]})
        return
    done_payload: dict[str, Any] = {
        "type": "done",
        "usage": _usage(final_usage),
        "latency_ms": round((time.monotonic() - stream.started_at) * 1000, 2),
    }
    if reasoning_parts:
        done_payload["reasoning"] = "".join(reasoning_parts)
    yield _sse(done_payload)


@router.post("/stream", summary="Stream a chat as server-sent events through the model router",
             response_model=None)
def stream(body: CompleteBody, request: Request) -> StreamingResponse:
    started = _router(request).stream(body.role, _completion_request(body), _preference(body.preference),
                                      _context(body))
    return StreamingResponse(
        _events(started),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/embed", summary="Create embeddings through the model router", response_model=dict)
def embed(body: EmbedBody, request: Request) -> dict:
    routed = _router(request).embed(EmbeddingRequest(model="", inputs=tuple(body.inputs)),
                                    _preference(body.preference), _context(body))
    result = routed.result
    return {"model": result.model, "vectors": [list(v) for v in result.vectors], "usage": _usage(result.usage),
            "route": _route_json(routed.route, routed.fallback, routed.attempts)}


@router.get("/router/health", summary="Model health and recent fallbacks", response_model=dict)
def router_health(request: Request) -> dict:
    current = _router(request)
    failovers = list(current.broker.failovers) if current.broker else []
    return {"models": current.health.snapshot(), "fallbacks": [e.as_json() for e in list(current.fallbacks)],
            "credential_failovers": failovers}

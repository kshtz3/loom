"""OpenTelemetry GenAI semantic convention attributes and span recording helpers."""
from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from providers.contracts import Usage

GEN_AI_SYSTEM = "gen_ai.system"
GEN_AI_OPERATION_NAME = "gen_ai.operation.name"
GEN_AI_REQUEST_MODEL = "gen_ai.request.model"
GEN_AI_RESPONSE_MODEL = "gen_ai.response.model"
GEN_AI_USAGE_INPUT_TOKENS = "gen_ai.usage.input_tokens"
GEN_AI_USAGE_OUTPUT_TOKENS = "gen_ai.usage.output_tokens"
GEN_AI_RESPONSE_FINISH_REASONS = "gen_ai.response.finish_reasons"

LOOM_ROLE = "loom.gateway.role"
LOOM_FALLBACK = "loom.gateway.fallback"
LOOM_LATENCY_MS = "loom.gateway.latency_ms"

MAX_SPANS = 200


@dataclass(frozen=True)
class GenAISpan:
    """Recorded OTel GenAI span snapshot for one gateway model call."""

    operation: str
    attributes: dict[str, Any]
    status: str = "ok"
    latency_ms: float = 0.0
    error_kind: str | None = None
    recorded_at: float = field(default_factory=time.time)


def build_genai_attributes(
    provider: str,
    request_model: str,
    operation: str = "chat",
    *,
    usage: Usage | None = None,
    response_model: str = "",
    finish_reason: str = "",
    role: str = "",
    fallback: bool = False,
    latency_ms: float | None = None,
) -> dict[str, Any]:
    """Build a dictionary of OpenTelemetry GenAI semantic convention attributes."""
    attrs: dict[str, Any] = {
        GEN_AI_SYSTEM: provider,
        GEN_AI_OPERATION_NAME: operation,
        GEN_AI_REQUEST_MODEL: request_model,
    }
    if response_model:
        attrs[GEN_AI_RESPONSE_MODEL] = response_model
    if usage is not None:
        attrs[GEN_AI_USAGE_INPUT_TOKENS] = usage.prompt_tokens
        attrs[GEN_AI_USAGE_OUTPUT_TOKENS] = usage.completion_tokens
    if finish_reason:
        attrs[GEN_AI_RESPONSE_FINISH_REASONS] = [finish_reason]
    if role:
        attrs[LOOM_ROLE] = role
    if fallback:
        attrs[LOOM_FALLBACK] = True
    if latency_ms is not None:
        attrs[LOOM_LATENCY_MS] = round(latency_ms, 2)
    return attrs


class TelemetryRecorder:
    """Thread-safe ring buffer and optional exporter hook for OTel GenAI spans."""

    def __init__(
        self,
        *,
        maxlen: int = MAX_SPANS,
        on_span: Callable[[GenAISpan], None] | None = None,
    ) -> None:
        self._spans: deque[GenAISpan] = deque(maxlen=maxlen)
        self._on_span = on_span
        self._lock = threading.Lock()

    def record(self, span: GenAISpan) -> GenAISpan:
        """Store a GenAI span and invoke the optional export hook."""
        with self._lock:
            self._spans.append(span)
        if self._on_span is not None:
            self._on_span(span)
        return span

    def snapshot(self) -> list[GenAISpan]:
        """Return a copy of recent GenAI spans."""
        with self._lock:
            return list(self._spans)

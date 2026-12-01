"""W3C traceparent propagation and OTel execute_tool span metadata helpers."""
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
import logging
import re
import secrets
import time
from typing import Any

logger = logging.getLogger(__name__)

_TRACEPARENT_RE = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")
_ALL_ZERO_TRACE = "0" * 32
_ALL_ZERO_SPAN = "0" * 16

_current_traceparent: ContextVar[str | None] = ContextVar("loom_mcp_traceparent", default=None)


@dataclass(frozen=True)
class TraceContext:
    """Parsed W3C traceparent context."""

    version: str
    trace_id: str
    span_id: str
    trace_flags: str
    raw: str


@dataclass
class ExecuteToolSpan:
    """Structured OpenTelemetry-compatible metadata for an execute_tool invocation."""

    span_name: str
    operation_name: str
    tool_name: str
    trace_id: str
    span_id: str
    parent_span_id: str | None
    traceparent: str
    start_time_ns: int
    end_time_ns: int | None = None
    duration_ms: float | None = None
    status: str = "ok"
    error_code: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)


def parse_traceparent(header: str | None) -> TraceContext | None:
    """Parse and validate a W3C traceparent header, returning None if missing or invalid."""
    if not isinstance(header, str):
        return None
    normalized = header.strip().lower()
    match = _TRACEPARENT_RE.match(normalized)
    if match is None:
        return None
    trace_id, span_id, trace_flags = match.groups()
    if trace_id == _ALL_ZERO_TRACE or span_id == _ALL_ZERO_SPAN:
        return None
    return TraceContext(
        version="00",
        trace_id=trace_id,
        span_id=span_id,
        trace_flags=trace_flags,
        raw=normalized,
    )


def build_traceparent(trace_id: str, span_id: str, trace_flags: str = "01") -> str:
    """Format a W3C traceparent header string."""
    return f"00-{trace_id}-{span_id}-{trace_flags}"


def new_child_traceparent(parent_header: str | None = None) -> tuple[str, str, str, str | None]:
    """Create a child traceparent, preserving trace_id when parent_header is valid."""
    parsed = parse_traceparent(parent_header)
    span_id = secrets.token_hex(8)
    if parsed is not None:
        header = build_traceparent(parsed.trace_id, span_id, parsed.trace_flags)
        return header, parsed.trace_id, span_id, parsed.span_id
    trace_id = secrets.token_hex(16)
    header = build_traceparent(trace_id, span_id, "01")
    return header, trace_id, span_id, None


def get_traceparent() -> str | None:
    """Return the active W3C traceparent header for the current execution context."""
    return _current_traceparent.get()


def set_traceparent(header: str | None) -> Token[str | None]:
    """Bind a validated traceparent header into the current execution context."""
    parsed = parse_traceparent(header)
    return _current_traceparent.set(parsed.raw if parsed is not None else None)


def reset_traceparent(token: Token[str | None]) -> None:
    """Restore the previous traceparent context token."""
    _current_traceparent.reset(token)


@contextmanager
def execute_tool_span(
    tool_name: str,
    *,
    group: str,
    risk_class: str,
    project_id: str | None = None,
    agent_id: str | None = None,
    traceparent: str | None = None,
) -> Iterator[ExecuteToolSpan]:
    """Create and record an OTel-compatible execute_tool span with traceparent propagation."""
    parent = traceparent if traceparent is not None else get_traceparent()
    child_header, trace_id, span_id, parent_span_id = new_child_traceparent(parent)
    attributes: dict[str, Any] = {
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.tool.name": tool_name,
        "loom.tool.group": group,
        "loom.tool.risk_class": risk_class,
        "trace.id": trace_id,
        "span.id": span_id,
    }
    if parent_span_id is not None:
        attributes["parent.span.id"] = parent_span_id
    if project_id:
        attributes["loom.project_id"] = project_id
    if agent_id:
        attributes["loom.agent_id"] = agent_id

    span = ExecuteToolSpan(
        span_name=f"execute_tool {tool_name}",
        operation_name="execute_tool",
        tool_name=tool_name,
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=parent_span_id,
        traceparent=child_header,
        start_time_ns=time.time_ns(),
        attributes=attributes,
    )
    ctx_token = _current_traceparent.set(child_header)
    try:
        yield span
    except Exception as exc:
        span.status = "error"
        span.error_code = getattr(exc, "code", type(exc).__name__)
        raise
    finally:
        reset_traceparent(ctx_token)
        span.end_time_ns = time.time_ns()
        span.duration_ms = round((span.end_time_ns - span.start_time_ns) / 1_000_000.0, 3)
        logger.info(
            "execute_tool span=%s trace_id=%s span_id=%s status=%s duration_ms=%s",
            span.tool_name,
            span.trace_id,
            span.span_id,
            span.status,
            span.duration_ms,
        )


__all__ = [
    "ExecuteToolSpan",
    "TraceContext",
    "build_traceparent",
    "execute_tool_span",
    "get_traceparent",
    "new_child_traceparent",
    "parse_traceparent",
    "reset_traceparent",
    "set_traceparent",
]

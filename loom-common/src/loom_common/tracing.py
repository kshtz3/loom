"""W3C trace context (`traceparent`) propagation and HTTP request metrics as a pure ASGI middleware."""
from __future__ import annotations

import re
import secrets
import time
from contextvars import ContextVar
from typing import NamedTuple

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from loom_common.metrics import shared_metrics

TRACEPARENT_HEADER = "traceparent"
_TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")
ZERO_TRACE_ID = "0" * 32
ZERO_SPAN_ID = "0" * 16
traceparent_var: ContextVar[str | None] = ContextVar("loom_traceparent", default=None)
UNMATCHED_ROUTE = "unmatched"


class TraceContext(NamedTuple):
    """The parts of a valid traceparent value."""

    trace_id: str
    span_id: str
    flags: str


def parse_traceparent(value: str | None) -> TraceContext | None:
    """Parse a version 00 traceparent. Returns None for anything malformed or all-zero."""
    match = _TRACEPARENT.match((value or "").strip())
    if match is None or match.group(1) == ZERO_TRACE_ID or match.group(2) == ZERO_SPAN_ID:
        return None
    return TraceContext(match.group(1), match.group(2), match.group(3))


def child_traceparent(parent: str | None = None) -> str:
    """A traceparent that keeps the parent's trace id with a fresh span id, or a new root when none is valid."""
    context = parse_traceparent(parent)
    trace_id = context.trace_id if context else secrets.token_hex(16)
    flags = context.flags if context else "01"
    return f"00-{trace_id}-{secrets.token_hex(8)}-{flags}"


def current_traceparent() -> str | None:
    """The traceparent of the request being handled, for outbound calls."""
    return traceparent_var.get()


def _incoming(scope: Scope) -> str | None:
    for name, value in scope["headers"]:
        if name.decode("latin-1").lower() == TRACEPARENT_HEADER:
            return value.decode("latin-1")
    return None


class ObservabilityMiddleware:
    """Continues or starts a trace, echoes it in the response, and records request count and latency."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        traceparent = child_traceparent(_incoming(scope))
        token = traceparent_var.set(traceparent)
        scope.setdefault("state", {})["traceparent"] = traceparent
        status = {"code": 500}
        started = time.perf_counter()

        async def send_traced(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                MutableHeaders(scope=message)[TRACEPARENT_HEADER] = traceparent
            await send(message)

        try:
            await self.app(scope, receive, send_traced)
        finally:
            route = getattr(scope.get("route"), "path", UNMATCHED_ROUTE)
            labels = {"method": scope["method"], "route": route, "status": str(status["code"])}
            shared_metrics.inc("loom_http_requests_total", **labels)
            shared_metrics.observe("loom_http_request_seconds", time.perf_counter() - started,
                             method=scope["method"], route=route)
            traceparent_var.reset(token)

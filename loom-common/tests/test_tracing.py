"""Tests for W3C traceparent handling and the observability middleware in loom_common.tracing."""
import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from loom_common import tracing
from loom_common.metrics import shared_metrics

PARENT = "00-" + "a" * 32 + "-" + "b" * 16 + "-00"


def test_parse_accepts_valid_version_00_and_rejects_bad_or_zero_ids() -> None:
    assert tracing.parse_traceparent(f"  {PARENT} ") == tracing.TraceContext("a" * 32, "b" * 16, "00")
    assert tracing.parse_traceparent(None) is None
    assert tracing.parse_traceparent("garbage") is None
    assert tracing.parse_traceparent("01-" + "a" * 32 + "-" + "b" * 16 + "-00") is None
    assert tracing.parse_traceparent(f"00-{tracing.ZERO_TRACE_ID}-{'b' * 16}-01") is None
    assert tracing.parse_traceparent(f"00-{'a' * 32}-{tracing.ZERO_SPAN_ID}-01") is None


def test_child_keeps_parent_trace_and_flags_with_a_new_span() -> None:
    child = tracing.parse_traceparent(tracing.child_traceparent(PARENT))
    assert child is not None
    assert child.trace_id == "a" * 32 and child.flags == "00" and child.span_id != "b" * 16


def test_child_without_valid_parent_is_a_sampled_root() -> None:
    root = tracing.parse_traceparent(tracing.child_traceparent("not-a-traceparent"))
    assert root is not None and root.flags == "01" and root.trace_id != "a" * 32


def _run(app: Any, scope: dict[str, Any]) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b""}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    asyncio.run(tracing.ObservabilityMiddleware(app)(scope, receive, send))
    return sent


def test_http_request_continues_the_trace_echoes_it_and_records_metrics() -> None:
    seen: dict[str, Any] = {}

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        seen["current"] = tracing.current_traceparent()
        scope["route"] = SimpleNamespace(path="/items/{id}")
        await send({"type": "http.response.start", "status": 201, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    labels = {"method": "POST", "route": "/items/{id}", "status": "201"}
    before = shared_metrics.value("loom_http_requests_total", **labels)
    scope = {"type": "http", "method": "POST", "headers": [(b"Traceparent", PARENT.encode("latin-1"))]}
    sent = _run(app, scope)
    echoed = dict(sent[0]["headers"])[b"traceparent"].decode("latin-1")
    assert echoed == seen["current"] == scope["state"]["traceparent"]
    assert echoed.startswith("00-" + "a" * 32 + "-")
    assert shared_metrics.value("loom_http_requests_total", **labels) == before + 1
    assert tracing.current_traceparent() is None


def test_failed_request_counts_as_500_on_the_unmatched_route() -> None:
    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        raise RuntimeError("boom")

    labels = {"method": "GET", "route": tracing.UNMATCHED_ROUTE, "status": "500"}
    before = shared_metrics.value("loom_http_requests_total", **labels)
    with pytest.raises(RuntimeError):
        _run(app, {"type": "http", "method": "GET", "headers": []})
    assert shared_metrics.value("loom_http_requests_total", **labels) == before + 1


def test_non_http_scopes_pass_through_untouched() -> None:
    calls: list[str] = []

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        calls.append(scope["type"])

    _run(app, {"type": "lifespan"})
    assert calls == ["lifespan"]

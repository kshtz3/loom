"""Trace context propagation and Prometheus metrics (task 11.1)."""
from fastapi.testclient import TestClient
from hypothesis import given, settings as hyp_settings, strategies as st

from config import settings
from loom_common.metrics import MetricsRegistry, shared_metrics
from loom_common.tracing import child_traceparent, parse_traceparent
from main import app

PARENT = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
OPERATOR = {"x-loom-token": settings.api_token}


def test_incoming_trace_id_is_kept_with_a_new_span_id() -> None:
    reply = TestClient(app).get("/api/meta", headers={"traceparent": PARENT})
    echoed = parse_traceparent(reply.headers["traceparent"])
    assert echoed is not None and echoed.trace_id == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert echoed.span_id != "00f067aa0ba902b7"


def test_missing_or_malformed_traceparent_starts_a_new_trace() -> None:
    for header in ({}, {"traceparent": "garbage"}, {"traceparent": "00-" + "0" * 32 + "-00f067aa0ba902b7-01"}):
        reply = TestClient(app).get("/api/meta", headers=header)
        assert parse_traceparent(reply.headers["traceparent"]) is not None


@hyp_settings(max_examples=100, deadline=None)
@given(trace=st.text("0123456789abcdef", min_size=32, max_size=32).filter(lambda t: set(t) != {"0"}),
       span=st.text("0123456789abcdef", min_size=16, max_size=16).filter(lambda t: set(t) != {"0"}))
def test_property_child_traceparent_keeps_the_trace_id(trace: str, span: str) -> None:
    """Feature: loom-platform, Property 20: A child span keeps the trace id and always gets a new span id."""
    parent = f"00-{trace}-{span}-01"
    child = parse_traceparent(child_traceparent(parent))
    assert child is not None and child.trace_id == trace and child.flags == "01"


def test_metrics_endpoint_needs_an_admin_and_counts_requests() -> None:
    client = TestClient(app)
    assert client.get("/api/metrics").status_code == 401
    before = shared_metrics.value("loom_http_requests_total", method="GET", route="/api/meta", status="200")
    client.get("/api/meta")
    text = client.get("/api/metrics", headers=OPERATOR).text
    assert shared_metrics.value("loom_http_requests_total", method="GET", route="/api/meta", status="200") == before + 1
    assert "# TYPE loom_http_requests_total counter" in text
    assert 'loom_http_request_seconds_bucket{method="GET",route="/api/meta",le="+Inf"}' in text


def test_registry_renders_counters_gauges_and_histograms() -> None:
    local = MetricsRegistry(buckets=(1.0, 5.0))
    local.describe("jobs_total", "counter", "Jobs")
    local.inc("jobs_total", state="done")
    local.inc("jobs_total", 2, state="done")
    local.set("queue_depth", 7)
    local.observe("latency", 0.5)
    local.observe("latency", 3.0)
    text = local.render()
    assert 'jobs_total{state="done"} 3' in text and "queue_depth 7" in text
    assert 'latency_bucket{le="1"} 1' in text and 'latency_bucket{le="+Inf"} 2' in text
    assert "latency_sum 3.5" in text and "latency_count 2" in text

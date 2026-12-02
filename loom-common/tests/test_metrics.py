"""Tests for the Prometheus text registry in loom_common.metrics."""
from loom_common.metrics import MetricsRegistry


def test_counter_adds_per_label_set_and_unwritten_series_read_zero() -> None:
    registry = MetricsRegistry()
    registry.inc("jobs_total", route="/a")
    registry.inc("jobs_total", amount=2, route="/a")
    registry.inc("jobs_total", route="/b")
    assert registry.value("jobs_total", route="/a") == 3.0
    assert registry.value("jobs_total", route="/b") == 1.0
    assert registry.value("jobs_total", route="/missing") == 0.0
    assert registry.value("never_written") == 0.0


def test_gauge_set_replaces_the_value() -> None:
    registry = MetricsRegistry()
    registry.set("queue_depth", 5)
    registry.set("queue_depth", 2.5)
    assert registry.value("queue_depth") == 2.5


def test_render_uses_described_type_and_help_and_escapes_label_values() -> None:
    registry = MetricsRegistry()
    registry.describe("jobs_total", "counter", "Jobs by route")
    registry.inc("jobs_total", route='a"b\\c\nd')
    registry.set("plain", 1.5)
    text = registry.render()
    assert "# HELP jobs_total Jobs by route\n# TYPE jobs_total counter\n" in text
    assert 'jobs_total{route="a\\"b\\\\c\\nd"} 1\n' in text
    assert "# TYPE plain gauge\nplain 1.5\n" in text
    assert text.endswith("\n")


def test_histogram_buckets_are_cumulative_with_sum_and_count() -> None:
    registry = MetricsRegistry(buckets=(1.0, 0.1))
    registry.observe("latency", 0.05, route="/x")
    registry.observe("latency", 0.5, route="/x")
    registry.observe("latency", 3.0, route="/x")
    text = registry.render()
    assert "# TYPE latency histogram" in text
    assert 'latency_bucket{route="/x",le="0.1"} 1\n' in text
    assert 'latency_bucket{route="/x",le="1"} 2\n' in text
    assert 'latency_bucket{route="/x",le="+Inf"} 3\n' in text
    assert f'latency_sum{{route="/x"}} {0.05 + 0.5 + 3.0!r}\n' in text
    assert 'latency_count{route="/x"} 3\n' in text


def test_empty_registry_renders_a_single_newline() -> None:
    assert MetricsRegistry().render() == "\n"

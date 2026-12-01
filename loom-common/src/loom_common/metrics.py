"""A small thread-safe metrics registry that renders the Prometheus text exposition format."""
from __future__ import annotations

import threading
from collections.abc import Mapping, Sequence

DEFAULT_BUCKETS: tuple[float, ...] = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
LabelKey = tuple[tuple[str, str], ...]


def _key(labels: Mapping[str, str]) -> LabelKey:
    return tuple(sorted((name, str(value)) for name, value in labels.items()))


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _render_labels(key: LabelKey, extra: Sequence[tuple[str, str]] = ()) -> str:
    pairs = [*key, *extra]
    if not pairs:
        return ""
    return "{" + ",".join(f'{name}="{_escape(value)}"' for name, value in pairs) + "}"


def _number(value: float) -> str:
    return repr(float(value)) if value != int(value) else str(int(value))


class MetricsRegistry:
    """Counters, gauges and histograms keyed by name and label set."""

    def __init__(self, buckets: Sequence[float] = DEFAULT_BUCKETS) -> None:
        self._buckets = tuple(sorted(buckets))
        self._lock = threading.Lock()
        self._help: dict[str, tuple[str, str]] = {}
        self._values: dict[str, dict[LabelKey, float]] = {}
        self._hist: dict[str, dict[LabelKey, list[float]]] = {}

    def describe(self, name: str, kind: str, help_text: str) -> None:
        """Register the type (`counter`, `gauge` or `histogram`) and help text of a metric."""
        with self._lock:
            self._help[name] = (kind, help_text)

    def inc(self, name: str, amount: float = 1.0, **labels: str) -> None:
        """Add to a counter."""
        with self._lock:
            series = self._values.setdefault(name, {})
            series[_key(labels)] = series.get(_key(labels), 0.0) + amount

    def set(self, name: str, value: float, **labels: str) -> None:
        """Set a gauge."""
        with self._lock:
            self._values.setdefault(name, {})[_key(labels)] = float(value)

    def observe(self, name: str, value: float, **labels: str) -> None:
        """Record one histogram observation (bucket counts, then sum, then count)."""
        with self._lock:
            series = self._hist.setdefault(name, {})
            row = series.setdefault(_key(labels), [0.0] * (len(self._buckets) + 2))
            for index, bound in enumerate(self._buckets):
                if value <= bound:
                    row[index] += 1
            row[-2] += value
            row[-1] += 1

    def value(self, name: str, **labels: str) -> float:
        """Current value of a counter or gauge series, 0 when it has not been written."""
        with self._lock:
            return self._values.get(name, {}).get(_key(labels), 0.0)

    def render(self) -> str:
        """Prometheus text format for every series."""
        lines: list[str] = []
        with self._lock:
            names = sorted(set(self._values) | set(self._hist))
            for name in names:
                kind, help_text = self._help.get(name, ("histogram" if name in self._hist else "gauge", name))
                lines.append(f"# HELP {name} {help_text}")
                lines.append(f"# TYPE {name} {kind}")
                for key, value in sorted(self._values.get(name, {}).items()):
                    lines.append(f"{name}{_render_labels(key)} {_number(value)}")
                for key, row in sorted(self._hist.get(name, {}).items()):
                    for index, bound in enumerate(self._buckets):
                        lines.append(f"{name}_bucket{_render_labels(key, [('le', _number(bound))])} {_number(row[index])}")
                    lines.append(f"{name}_bucket{_render_labels(key, [('le', '+Inf')])} {_number(row[-1])}")
                    lines.append(f"{name}_sum{_render_labels(key)} {_number(row[-2])}")
                    lines.append(f"{name}_count{_render_labels(key)} {_number(row[-1])}")
        return "\n".join(lines) + "\n"


shared_metrics = MetricsRegistry()
shared_metrics.describe("loom_http_requests_total", "counter", "HTTP requests by method, route and status")
shared_metrics.describe("loom_http_request_seconds", "histogram", "HTTP request latency in seconds")

"""Unit tests for multi-helper benchmark telemetry aggregation (16.4)."""
from __future__ import annotations

from services.helper_benchmark import HelperTaskSample, summarize_helper_benchmarks


def test_summarize_helper_benchmarks_computes_cost_latency_and_catch_rate() -> None:
    samples = [
        HelperTaskSample("cline-nemotron", 10_000, 20_000, 1200, verified=True, cross_checked=True, defect_caught_in_pass2=True),
        HelperTaskSample("cline-nemotron", 8_000, 10_000, 800, verified=True, cross_checked=True, defect_caught_in_pass2=False),
        HelperTaskSample("antigravity", 12_000, 50_000, 2000, verified=True, cross_checked=False),
        HelperTaskSample("antigravity", 4_000, 10_000, 500, verified=False, cross_checked=True, defect_caught_in_pass2=True),
    ]
    summary = summarize_helper_benchmarks(samples)
    cline = summary["cline-nemotron"]
    assert cline["tasks_total"] == 2
    assert cline["tasks_verified"] == 2
    assert cline["verify_rate"] == 1.0
    assert cline["cost_per_verified_cents"] == 1.5
    assert cline["pass2_catch_rate"] == 0.5
    assert cline["p95_latency_ms"] == 1200

    ag = summary["antigravity"]
    assert ag["tasks_verified"] == 1
    assert ag["verify_rate"] == 0.5
    assert ag["cost_per_verified_cents"] == 6.0
    assert ag["pass2_catch_rate"] == 1.0


def test_summarize_helper_benchmarks_handles_empty_input() -> None:
    assert summarize_helper_benchmarks([]) == {}

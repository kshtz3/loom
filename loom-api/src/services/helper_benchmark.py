"""Multi-helper throughput, cost per verified task, and Pass 2 catch-rate telemetry (16.4)."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class HelperTaskSample:
    """One completed task execution sample for an agent helper."""

    helper_kind: str
    tokens_used: int
    cost_micro: int
    latency_ms: int
    verified: bool
    cross_checked: bool = False
    defect_caught_in_pass2: bool = False


def _percentile(values: list[int], pct: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, int(round((len(ordered) - 1) * pct))))
    return ordered[idx]


def summarize_helper_benchmarks(samples: Iterable[HelperTaskSample]) -> dict[str, dict[str, float | int]]:
    """Aggregate throughput, cost per verified task, p95 latency, and Pass 2 catch rate per helper."""
    grouped: dict[str, list[HelperTaskSample]] = defaultdict(list)
    for sample in samples:
        key = sample.helper_kind.strip().lower() or "unknown"
        grouped[key].append(sample)

    summary: dict[str, dict[str, float | int]] = {}
    for helper, rows in sorted(grouped.items()):
        total = len(rows)
        verified_count = sum(1 for r in rows if r.verified)
        cross_checked_count = sum(1 for r in rows if r.cross_checked)
        caught_count = sum(1 for r in rows if r.cross_checked and r.defect_caught_in_pass2)
        total_tokens = sum(max(0, r.tokens_used) for r in rows)
        total_cost_micro = sum(max(0, r.cost_micro) for r in rows)
        latencies = [max(0, r.latency_ms) for r in rows]

        cost_per_verified_cents = (
            round((total_cost_micro / 10_000.0) / verified_count, 4) if verified_count > 0 else 0.0
        )
        catch_rate = round(caught_count / cross_checked_count, 4) if cross_checked_count > 0 else 0.0
        verify_rate = round(verified_count / total, 4) if total > 0 else 0.0

        summary[helper] = {
            "tasks_total": total,
            "tasks_verified": verified_count,
            "verify_rate": verify_rate,
            "total_tokens": total_tokens,
            "total_cost_micro": total_cost_micro,
            "cost_per_verified_cents": cost_per_verified_cents,
            "avg_latency_ms": round(sum(latencies) / total, 1) if total > 0 else 0.0,
            "p95_latency_ms": _percentile(latencies, 0.95),
            "cross_checked_tasks": cross_checked_count,
            "pass2_defects_caught": caught_count,
            "pass2_catch_rate": catch_rate,
        }
    return summary

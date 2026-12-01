"""Helpers for the load suite: percentile maths and a small thread fan-out."""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor

# Documented thresholds (Requirements 42.1 to 42.4). docs/performance.md repeats them.
API_P95_SECONDS = 0.5
SSE_P95_DELAY_SECONDS = 2.0
CONCURRENT_AGENTS = 10
PROJECTS = 5
SSE_CLIENTS = 50


def percentile(values: Sequence[float], fraction: float) -> float:
    """Nearest-rank percentile, `fraction` between 0 and 1."""
    if not values:
        raise ValueError("no samples")
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[rank - 1]


def fan_out(workers: int, job: Callable[[int], list[float]]) -> list[float]:
    """Run `job(worker_index)` in `workers` threads and merge the latency samples."""
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return [sample for samples in pool.map(job, range(workers)) for sample in samples]

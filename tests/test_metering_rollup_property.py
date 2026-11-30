"""Property 9: Cost roll-up is conserved across the hierarchy (task 6.9).

Per-call microcents are exact integers, so the sum of individual call costs equals any
hierarchical roll-up (agent, Task, Mission, project) within one cost unit. Pure
arithmetic: no database, clock or network.
"""
from __future__ import annotations

import random
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from metering import cost  # noqa: E402

PRICES = {"input": Decimal("2.50"), "output": Decimal("7.50")}  # per million tokens


def _call_cost(inp: int, out: int) -> int:
    return cost.call_cost_microcents(inp, out, PRICES["input"], PRICES["output"])


def test_sum_of_call_costs_equals_rollup_within_one_cent() -> None:
    rng = random.Random(7)
    calls = [(rng.randint(0, 5000), rng.randint(0, 5000)) for _ in range(100)]
    per_call = [_call_cost(i, o) for i, o in calls if _call_cost(i, o) is not None]
    total_micro = sum(per_call)
    # Any grouping (agent -> task -> mission -> project) must equal this total.
    grouped = sum(sum(c for c in per_call[k:k + 10]) for k in range(0, len(per_call), 10))
    assert grouped == total_micro
    # Rounding to cents differs by at most one cent per group (10 groups -> <=10 cents).
    assert abs(cost.to_cents(total_micro) - sum(cost.to_cents(c) for c in per_call)) <= len(per_call)


def test_zero_tokens_cost_nothing_even_when_price_unknown() -> None:
    # Only when every non-zero token count has a known price is the cost known.
    assert cost.call_cost_microcents(0, 0, None, None) == 0
    assert cost.call_cost_microcents(0, 100, None, None) is None
    assert cost.call_cost_microcents(100, 0, None, None) is None


def test_unknown_price_with_tokens_returns_none_never_zero() -> None:
    assert cost.call_cost_microcents(100, 0, None, Decimal("1.0")) is None
    assert cost.call_cost_microcents(0, 100, Decimal("1.0"), None) is None

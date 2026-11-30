"""Property 7: Spawn and swarm-limit enforcement is sound (task 8.9).

`_evaluate_limits` is the pure spawn-guard decision: allowed iff every dimension
(concurrency, depth, spawn rate, mission budget) stays within its limit, and rejection
names the first exceeded limit and its value. No database.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from swarm.limits import _evaluate_limits  # noqa: E402


def test_allowed_when_every_dimension_within_limit() -> None:
    decision = _evaluate_limits(
        concurrent_agents=2, max_concurrent_agents=8,
        depth=1, max_depth=2,
        recent_spawns=3, max_spawn_rate=10,
        mission_spent_usd=1.0, estimated_cost_usd=0.5, mission_budget_usd=10.0,
    )
    assert decision.allowed is True
    assert decision.exceeded_limit is None


def test_rejection_names_first_exceeded_limit_and_value() -> None:
    decision = _evaluate_limits(
        concurrent_agents=8, max_concurrent_agents=8,
        depth=1, max_depth=2,
        recent_spawns=0, max_spawn_rate=10,
        mission_spent_usd=0.0, estimated_cost_usd=0.0, mission_budget_usd=None,
    )
    assert decision.allowed is False
    assert decision.exceeded_limit == "max_concurrent_agents"
    assert decision.limit_value == 8
    assert decision.actual_value == 8


def test_depth_exceeds_is_rejected() -> None:
    decision = _evaluate_limits(
        concurrent_agents=0, max_concurrent_agents=8,
        depth=3, max_depth=2,
        recent_spawns=0, max_spawn_rate=10,
        mission_spent_usd=0.0, estimated_cost_usd=0.0, mission_budget_usd=None,
    )
    assert decision.allowed is False
    assert decision.exceeded_limit == "max_depth"


def test_spawn_rate_exceeds_is_rejected() -> None:
    decision = _evaluate_limits(
        concurrent_agents=0, max_concurrent_agents=8,
        depth=1, max_depth=2,
        recent_spawns=10, max_spawn_rate=10,
        mission_spent_usd=0.0, estimated_cost_usd=0.0, mission_budget_usd=None,
    )
    assert decision.allowed is False
    assert decision.exceeded_limit == "max_spawn_rate"


def test_mission_budget_exceeds_is_rejected() -> None:
    decision = _evaluate_limits(
        concurrent_agents=0, max_concurrent_agents=8,
        depth=1, max_depth=2,
        recent_spawns=0, max_spawn_rate=10,
        mission_spent_usd=9.0, estimated_cost_usd=2.0, mission_budget_usd=10.0,
    )
    assert decision.allowed is False
    assert decision.exceeded_limit == "mission_budget_usd"

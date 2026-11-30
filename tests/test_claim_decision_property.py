"""Task 5.7: Property 3 - Exactly one claim is granted under concurrent requests.

`services.claims.decide_claim` is pure: given a task's status, assigned agent, the
requesting agent and whether a lease is held, it returns None (grant) or a structured
conflict code. Exactly one caller may be granted; every other caller gets a conflict.
No database or Valkey.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from services.claims import decide_claim  # noqa: E402


def test_exactly_one_grant_under_concurrent_requests() -> None:
    # First claimant (agent-1) on a ready, unassigned, unleased task is granted.
    assert decide_claim("ready", None, "agent-1", False) is None
    # After the grant the task is claimed/leased by agent-1.
    # A different agent is rejected as assigned elsewhere.
    assert decide_claim("claimed", "agent-1", "agent-2", True) == "assigned_elsewhere"
    # The same agent re-asking while the lease is held is rejected as leased.
    assert decide_claim("claimed", "agent-1", "agent-1", True) == "leased"


def test_grant_only_when_ready_unassigned_unleased() -> None:
    assert decide_claim("ready", None, "a", False) is None
    # Not claimable statuses are rejected even when unassigned/unleased.
    for status in ("done", "failed", "cancelled", "blocked", "in_review", "verifying"):
        assert decide_claim(status, None, "a", False) == "not_claimable"
    # Assigned to another agent is rejected.
    assert decide_claim("ready", "agent-1", "agent-2", False) == "assigned_elsewhere"
    # A held lease is rejected regardless of assignment.
    assert decide_claim("ready", None, "a", True) == "leased"
    assert decide_claim("ready", "agent-1", "agent-1", True) == "leased"

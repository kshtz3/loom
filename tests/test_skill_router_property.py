"""Tasks 6.18 (Property 15) and 10.10 (meta-skill approval gate, pure part).

Skill routing selection is pure: `select_skills`, `pick_within_caps`, `eligible_candidates`,
`role_permits` and `score_candidate` take only in-memory arguments. Covers:
- selection never exceeds the count cap or the token budget cap
- selection never returns a skill outside the eligible candidate set (meta-skill gate half:
  a `pending` skill is simply not in the candidate list, so it can never be selected)
- deterministic fallback is stable across repeated calls
"""
from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from skills.router import (  # noqa: E402
    Candidate,
    Selected,
    SkillStats,
    eligible_candidates,
    pick_within_caps,
    role_permits,
    score_candidate,
    select_skills,
)


def _candidate(skill_id: str, name: str, tokens: int = 10, roles=None) -> Candidate:
    return Candidate(
        skill_id=skill_id,
        skill_version_id=f"ver-{skill_id}",
        name=name,
        description=f"description for {name}",
        body_tokens=tokens,
        roles=frozenset(roles or []),
    )


def _stats(runs: int = 0, passes: int = 0, cost: float = 0.0) -> SkillStats:
    return SkillStats(runs=runs, passes=passes, avg_cost_cents=cost)


def test_selection_never_exceeds_count_cap() -> None:
    candidates = [_candidate(f"s{i}", f"skill-{i}", tokens=1) for i in range(10)]
    decision = select_skills(
        "task text", "dev", None, budget_tokens=1000,
        outcome_history={}, max_skills=3, candidates=candidates,
    )
    assert len(decision.selected) <= 3


def test_selection_never_exceeds_token_budget() -> None:
    candidates = [_candidate(f"s{i}", f"skill-{i}", tokens=100) for i in range(20)]
    decision = select_skills(
        "task text", "dev", None, budget_tokens=250,
        outcome_history={}, max_skills=20, candidates=candidates,
    )
    used = sum(item.candidate.body_tokens for item in decision.selected)
    assert used <= 250


def test_selection_never_returns_skill_outside_candidate_set() -> None:
    pool = [_candidate("a", "alpha"), _candidate("b", "beta")]
    decision = select_skills(
        "task text", "dev", None, budget_tokens=1000,
        outcome_history={}, max_skills=5, candidates=pool,
    )
    chosen_ids = {item.candidate.skill_id for item in decision.selected}
    assert chosen_ids <= {"a", "b"}


def test_role_ineligible_skill_is_never_selected() -> None:
    pool = [
        _candidate("a", "alpha", roles=["ops"]),
        _candidate("b", "beta", roles=["dev"]),
    ]
    # eligible_candidates is the pure role filter: ops-only skill is excluded for "dev".
    eligible = eligible_candidates(pool, "dev")
    assert [c.skill_id for c in eligible] == ["b"]

    # select_skills with matching text still never returns an ineligible skill.
    decision = select_skills(
        "description for beta", "dev", None, budget_tokens=1000,
        outcome_history={}, max_skills=5, candidates=pool,
    )
    chosen_ids = {item.candidate.skill_id for item in decision.selected}
    assert "a" not in chosen_ids


def test_pending_skill_not_in_candidates_can_never_be_selected() -> None:
    """Meta-skill gate half: a pending skill is excluded from candidates at load, so
    `select_skills` can never return it."""
    pool = [_candidate("a", "alpha")]  # "pending" skill simply isn't here
    decision = select_skills(
        "task text", "dev", None, budget_tokens=1000,
        outcome_history={}, max_skills=5, candidates=pool,
    )
    chosen_ids = {item.candidate.skill_id for item in decision.selected}
    assert "pending-skill" not in chosen_ids
    assert len(decision.selected) <= 1


def test_fallback_is_deterministic_and_stable() -> None:
    """Property 15 half: same input twice -> same skill set both times."""
    pool = [_candidate(f"s{i}", f"skill-{i}", tokens=5) for i in range(8)]
    history = {"s0": _stats(runs=5, passes=4), "s3": _stats(runs=2, passes=2)}
    d1 = select_skills(
        "implement login", "dev", None, budget_tokens=1000,
        outcome_history=history, max_skills=4, candidates=pool,
    )
    d2 = select_skills(
        "implement login", "dev", None, budget_tokens=1000,
        outcome_history=history, max_skills=4, candidates=pool,
    )
    assert [i.candidate.skill_id for i in d1.selected] == [i.candidate.skill_id for i in d2.selected]
    assert d1.used_fallback == d2.used_fallback


def test_pick_within_caps_enforces_both_limits() -> None:
    items = [Selected(_candidate(f"s{i}", f"s{i}", tokens=30), 0.5) for i in range(5)]
    chosen, used, skipped = pick_within_caps(items, budget_tokens=100, max_skills=2)
    assert len(chosen) <= 2
    assert used <= 100


def test_role_permits_empty_roles_suits_everyone() -> None:
    assert role_permits(_candidate("a", "a", roles=set()), "any-role") is True


def test_score_candidate_is_bounded_in_zero_one() -> None:
    cand = _candidate("a", "a")
    score = score_candidate(cand, 0.8, "dev", {})
    assert 0.0 <= score <= 1.0

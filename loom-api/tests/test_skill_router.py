"""Skill_Router selection, fallback and swarm-plan integration.

**Validates: Requirements 46.1, 46.2, 46.3, 46.4, 46.5, 46.6, 47.1, 47.2**
"""
from pathlib import Path

import pytest
from sqlalchemy import text

from lib.db import SessionLocal
from models.project import Project
from skills import presets, registry, router
from skills.router import Candidate, RoutingModelUnavailable, SkillStats
from skills.swarm_routing import AgentSlot, plan_agent_choices, select_preset

PROJECT = "router-proj"
APPROVED = frozenset({"mit"})
TABLES = "preset_skills, presets, skill_outcomes, skill_activations, skill_resources, skill_versions, skills"


def _cand(name: str, description: str = "", tokens: int = 10, roles=(), skill_id: str | None = None) -> Candidate:
    return Candidate(skill_id or f"id-{name}", f"v-{name}", name, description, tokens,
                     tuple(router.embed_text(f"{name} {description}")), frozenset(roles))


def _select(task, cands, budget=1000, cap=5, history=None, role="coder", **kw):
    return router.select_skills(task, role, PROJECT, budget, history or {}, cap, cands, **kw)


def _unavailable(_task: str):
    raise RoutingModelUnavailable("down")


def test_relevant_skill_ranks_first_and_irrelevant_is_excluded() -> None:
    cands = [_cand("git-safety", "Safe git branch and merge practice"),
             _cand("pdf-forms", "Fill in pdf forms")]
    decision = _select("review git branch merge safety", cands)
    assert [s.candidate.name for s in decision.selected] == ["git-safety"]
    assert not decision.used_fallback and "model routing" in decision.reasoning


def test_count_cap_and_token_cap_are_never_exceeded() -> None:
    cands = [_cand(f"lint-{i}", "lint code quality", tokens=40) for i in range(6)]
    assert len(_select("lint code quality", cands, cap=2).selected) == 2
    decision = _select("lint code quality", cands, budget=100)
    assert decision.tokens_used <= 100 and len(decision.selected) == 2
    assert _select("lint code quality", cands, cap=0).selected == []
    assert "Skipped for token budget" in decision.reasoning


def test_oversized_skill_is_skipped_but_smaller_ones_still_fit() -> None:
    cands = [_cand("big-lint", "lint code quality", tokens=900), _cand("small-lint", "lint code", tokens=50)]
    decision = _select("lint code quality", cands, budget=100)
    assert [s.candidate.name for s in decision.selected] == ["small-lint"]


def test_role_restriction_excludes_skills_for_other_roles() -> None:
    cands = [_cand("deploy-ops", "deploy release", roles=("devops",)),
             _cand("deploy-any", "deploy release")]
    names = [s.candidate.name for s in _select("deploy release", cands, role="coder").selected]
    assert names == ["deploy-any"]
    names = [s.candidate.name for s in _select("deploy release", cands, role="devops").selected]
    assert names[0] == "deploy-ops"


def test_past_success_breaks_a_relevance_tie() -> None:
    cands = [_cand("alpha", "format code style"), _cand("beta", "format code style")]
    history = {"id-beta": SkillStats(runs=10, passes=10, avg_cost_cents=5)}
    assert _select("format code style", cands, history=history).selected[0].candidate.name == "beta"


def test_fallback_ranks_preset_skills_by_history_without_embedding() -> None:
    cands = [_cand("a-skill"), _cand("b-skill"), _cand("c-skill")]
    history = {"id-b-skill": SkillStats(5, 5, 10), "id-a-skill": SkillStats(5, 1, 10)}
    decision = _select("anything", cands, history=history, task_embedder=_unavailable,
                       preset_skill_ids=["id-a-skill", "id-b-skill"])
    assert decision.used_fallback and "unavailable" in decision.reasoning
    assert [s.candidate.name for s in decision.selected] == ["b-skill", "a-skill"]


def test_fallback_is_stable_across_candidate_order_and_respects_caps() -> None:
    cands = [_cand(f"s{i}", tokens=30) for i in range(5)]
    first = _select("t", cands, budget=70, cap=3, task_embedder=_unavailable)
    second = _select("t", list(reversed(cands)), budget=70, cap=3, task_embedder=_unavailable)
    assert first.skill_version_ids == second.skill_version_ids and len(first.selected) == 2


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    if session.get(Project, PROJECT) is None:
        session.add(Project(id=PROJECT, name="Router", root_path="/projects/router"))
    session.commit()
    yield session
    session.rollback()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.commit()
    session.close()


def _import(db, root: Path, name: str, description: str, license_id: str = "MIT", roles: str = "") -> str:
    folder = root / name
    folder.mkdir(parents=True)
    meta = [f"metadata:\n  roles: {roles}"] if roles else []
    lines = ["---", f"name: {name}", f"description: {description}", f"license: {license_id}", *meta, "---",
             "Body " * 20]
    (folder / "SKILL.md").write_text("\n".join(lines), encoding="utf-8")
    return registry.import_skill(db, folder, approved=APPROVED).skill.id


def test_only_enabled_licence_approved_skills_are_candidates(db, tmp_path: Path) -> None:
    on = _import(db, tmp_path, "lint-code", "lint code quality")
    off = _import(db, tmp_path, "lint-more", "lint code quality")
    bad = _import(db, tmp_path, "lint-gpl", "lint code quality", license_id="GPL-3.0")
    registry.set_enabled(db, on, True, approved=APPROVED)
    registry.set_enabled(db, bad, True, approved=frozenset({"mit", "gpl-3.0"}))
    decision = router.route_skills(db, "lint code quality", "coder", PROJECT, 1000, max_skills=5, approved=APPROVED)
    assert [s.candidate.skill_id for s in decision.selected] == [on] and off not in decision.reasoning


def test_swarm_plan_choices_use_preset_budget_and_record_reasoning(db, tmp_path: Path) -> None:
    skill = _import(db, tmp_path, "lint-code", "lint code quality", roles="coder")
    registry.set_enabled(db, skill, True, approved=APPROVED)
    preset = presets.create_preset(db, name="coder-default", role_id="coder", model_route={"model": "m"},
                                   token_budget=500, skill_ids=[skill])
    assert select_preset(db, "coder", PROJECT)["id"] == preset["id"]
    assert select_preset(db, "reviewer", PROJECT) is None
    plan = plan_agent_choices(db, [AgentSlot("coder", "lint code quality"), AgentSlot("reviewer", "lint code")],
                              PROJECT, approved=APPROVED)
    first, second = plan["agents"]
    assert plan["agent_count"] == 2 and first["preset_id"] == preset["id"] and first["token_budget"] == 500
    assert len(first["skill_version_ids"]) == 1 and first["reasoning"]
    assert second["preset_id"] is None and second["skill_version_ids"] == []
    down = plan_agent_choices(db, [AgentSlot("coder", "x")], PROJECT, task_embedder=_unavailable, approved=APPROVED)
    assert down["agents"][0]["used_fallback"] and len(down["agents"][0]["skill_version_ids"]) == 1

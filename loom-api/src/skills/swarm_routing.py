"""Per-agent preset and Skill choices for a Swarm plan (BR-SWARM-002).

`compute_swarm_plan` (task 8.11) sizes and roles the Swarm first. It then calls `plan_agent_choices` with
one slot per planned agent. Routing never changes the agent count or the roles; it only spends the token
budget the chosen Model_Preset already fixes. The returned dict is recorded on the `plan_versions` row.
"""
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy.orm import Session

from models.preset import GLOBAL_SCOPE
from skills import presets, router
from skills.embedding import embed_text

DEFAULT_AGENT_BUDGET_TOKENS = 4000


@dataclass(frozen=True)
class AgentSlot:
    """One planned agent: its role and the Task text it is expected to work on."""

    role: str
    task_text: str


def select_preset(db: Session, role: str, project_id: str | None) -> dict | None:
    """Latest preset for `role`. A project-scoped preset wins over a global one; ties break by name."""
    visible = [p for p in presets.list_presets(db, project_id) if p["role_id"] == role]
    visible.sort(key=lambda p: (p["project_id"] is None, p["name"]))
    return visible[0] if visible else None


def plan_agent_choices(db: Session, slots: list[AgentSlot], project_id: str | None, *,
                       outcome_history: Mapping[str, router.SkillStats] | None = None,
                       max_skills: int = router.DEFAULT_MAX_SKILLS,
                       default_budget_tokens: int = DEFAULT_AGENT_BUDGET_TOKENS,
                       task_embedder: router.TaskEmbedder = embed_text,
                       approved: frozenset[str] | None = None) -> dict:
    """Choose a preset and Skill set for every slot, in slot order, and return the combined decision."""
    history = outcome_history if outcome_history is not None else router.load_outcome_history(db)
    candidates = router.load_candidates(db, approved)
    agents = []
    for index, slot in enumerate(slots):
        preset = select_preset(db, slot.role, project_id)
        budget = preset["token_budget"] if preset else default_budget_tokens
        decision = router.select_skills(slot.task_text, slot.role, project_id, budget, history, max_skills,
                                        candidates, preset["skill_ids"] if preset else None, task_embedder)
        agents.append({
            "index": index, "role": slot.role, "preset_id": preset["id"] if preset else None,
            "preset_name": preset["name"] if preset else None,
            "preset_scope": ("global" if preset["project_id"] is None else "project") if preset else None,
            "token_budget": budget, "skill_version_ids": decision.skill_version_ids,
            "tokens_used": decision.tokens_used, "used_fallback": decision.used_fallback,
            "reasoning": decision.reasoning,
        })
    return {"project_id": project_id or GLOBAL_SCOPE, "agent_count": len(slots), "agents": agents}

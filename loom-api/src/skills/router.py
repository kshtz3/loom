"""Skill_Router: choose which enabled Skills an agent activates for one Attempt (BR-ROUTE-001).

Selection reads Skill metadata only (name, description and the declared `roles` tag), never the body
(progressive disclosure). Candidates are ranked by relevance to the Task text, role fit, past
Skill_Outcome success and cost. One pass then enforces the hard count cap and the token budget cap, so
neither can be exceeded. When the routing model is unavailable the router takes the deterministic
fallback: the Model_Preset's default Skills ranked by outcome history, with no embedding step.

Embeddings are stored as JSON vectors (see `skills.embedding`), so similarity is computed here, not by
the database. The ranking and selection functions are pure so they can be tested without a database.
"""
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from sqlalchemy import Integer, case, func, select
from sqlalchemy.orm import Session

from lib.timeutil import new_id
from models.skill import Skill, SkillActivation, SkillOutcome, SkillVersion
from skills import licenses
from skills.embedding import embed_text

DEFAULT_MAX_SKILLS = 5
MIN_RELEVANCE = 0.05
SIMILARITY_WEIGHT = 0.7
TEXT_WEIGHT = 0.3
SCORE_WEIGHTS = {"relevance": 0.45, "role": 0.2, "success": 0.25, "cost": 0.1}
NEUTRAL = 0.5
COST_SCALE_CENTS = 100.0
_WORD = re.compile(r"[a-z0-9]+")
_SPLIT = re.compile(r"[,\s]+")

TaskEmbedder = Callable[[str], list[float]]


class RoutingModelUnavailable(Exception):
    """Raised by a task embedder when the routing model cannot be reached."""


@dataclass(frozen=True)
class Candidate:
    """Metadata-level view of one enabled Skill_Version."""

    skill_id: str
    skill_version_id: str
    name: str
    description: str
    body_tokens: int
    embedding: tuple[float, ...] = ()
    roles: frozenset[str] = frozenset()


@dataclass(frozen=True)
class SkillStats:
    """Aggregated Skill_Outcome data for one Skill."""

    runs: int = 0
    passes: int = 0
    avg_cost_cents: float = 0.0


@dataclass(frozen=True)
class Selected:
    candidate: Candidate
    score: float


@dataclass
class RouteDecision:
    selected: list[Selected] = field(default_factory=list)
    used_fallback: bool = False
    tokens_used: int = 0
    reasoning: str = ""

    @property
    def skill_version_ids(self) -> list[str]:
        return [item.candidate.skill_version_id for item in self.selected]


def declared_roles(frontmatter: dict) -> frozenset[str]:
    """Roles named by the Skill's `metadata.roles` tag (comma or space separated, or a list)."""
    metadata = frontmatter.get("metadata") or {}
    raw = metadata.get("roles") if isinstance(metadata, dict) else None
    items = raw if isinstance(raw, (list, tuple)) else _SPLIT.split(str(raw or ""))
    return frozenset(str(item).strip().lower() for item in items if str(item).strip())


def role_permits(candidate: Candidate, role: str) -> bool:
    """A Skill with no declared roles suits every role; otherwise the role must be listed."""
    return not candidate.roles or role.strip().lower() in candidate.roles


def role_fit(candidate: Candidate, role: str) -> float:
    if not candidate.roles:
        return NEUTRAL
    return 1.0 if role.strip().lower() in candidate.roles else 0.0


def success_rate(stats: SkillStats | None) -> float:
    """Laplace-smoothed pass rate; a Skill with no history scores neutral."""
    if stats is None or stats.runs <= 0:
        return NEUTRAL
    return (stats.passes + 1) / (stats.runs + 2)


def cost_term(stats: SkillStats | None) -> float:
    """Inverse-cost term in (0, 1]; a Skill with no history scores neutral."""
    if stats is None or stats.runs <= 0:
        return NEUTRAL
    return 1.0 / (1.0 + max(stats.avg_cost_cents, 0.0) / COST_SCALE_CENTS)


def cosine(left: tuple[float, ...] | list[float], right: tuple[float, ...] | list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    norm = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
    return dot / norm if norm else 0.0


def text_overlap(task: str, candidate: Candidate) -> float:
    """Share of the Skill's name and description words that also appear in the Task text."""
    task_words = set(_WORD.findall(task.lower()))
    skill_words = set(_WORD.findall(f"{candidate.name.replace('-', ' ')} {candidate.description}".lower()))
    if not task_words or not skill_words:
        return 0.0
    return len(task_words & skill_words) / len(skill_words)


def relevance(task: str, task_vector: list[float], candidate: Candidate) -> float:
    similarity = max(cosine(task_vector, candidate.embedding), 0.0)
    return SIMILARITY_WEIGHT * similarity + TEXT_WEIGHT * text_overlap(task, candidate)


def score_candidate(candidate: Candidate, relevance_value: float, role: str,
                    history: Mapping[str, SkillStats]) -> float:
    """Bounded weighted sum in [0, 1]; pure given its inputs."""
    stats = history.get(candidate.skill_id)
    parts = {"relevance": min(relevance_value, 1.0), "role": role_fit(candidate, role),
             "success": success_rate(stats), "cost": cost_term(stats)}
    return round(sum(SCORE_WEIGHTS[key] * value for key, value in parts.items()), 6)


def fallback_key(candidate: Candidate, history: Mapping[str, SkillStats]) -> tuple:
    stats = history.get(candidate.skill_id)
    runs, passes = (stats.runs, stats.passes) if stats else (0, 0)
    cost = stats.avg_cost_cents if stats else 0.0
    return (-success_rate(stats), -passes, runs, cost, candidate.name, candidate.skill_version_id)


def pick_within_caps(ranked: list[Selected], budget_tokens: int, max_skills: int) -> tuple[list[Selected], int, list[str]]:
    """One pass that enforces the count cap and the token cap. Returns (selected, tokens, skipped names)."""
    chosen: list[Selected] = []
    used = 0
    skipped: list[str] = []
    for item in ranked:
        if len(chosen) >= max_skills:
            break
        if used + item.candidate.body_tokens > budget_tokens:
            skipped.append(item.candidate.name)
            continue
        chosen.append(item)
        used += item.candidate.body_tokens
    return chosen, used, skipped


def _describe(mode: str, role: str, project: str | None, eligible: int, chosen: list[Selected], used: int,
              budget: int, max_skills: int, skipped: list[str]) -> str:
    picks = ", ".join(f"{item.candidate.name} ({item.score:.3f})" for item in chosen) or "none"
    text = (f"{mode} routing for role {role}" + (f" in project {project}" if project else "")
            + f": {eligible} eligible, selected {len(chosen)}/{max_skills} using {used}/{budget} tokens: {picks}.")
    if skipped:
        text += " Skipped for token budget: " + ", ".join(skipped) + "."
    return text


def eligible_candidates(candidates: list[Candidate], role: str) -> list[Candidate]:
    """Candidates permitted for `role`, in a stable order. Enablement and licence are filtered at load."""
    return sorted((c for c in candidates if role_permits(c, role)), key=lambda c: (c.name, c.skill_version_id))


def select_skills(task: str, role: str, project: str | None, budget_tokens: int, outcome_history: Mapping[str, SkillStats],
                  max_skills: int, candidates: list[Candidate], preset_skill_ids: list[str] | None = None,
                  task_embedder: TaskEmbedder = embed_text) -> RouteDecision:
    """Choose Skills from `candidates`. Uses the fallback when `task_embedder` raises RoutingModelUnavailable."""
    pool = eligible_candidates(candidates, role)
    cap = max(max_skills, 0)
    budget = max(budget_tokens, 0)
    try:
        vector = task_embedder(task)
    except RoutingModelUnavailable:
        return _fallback(pool, role, project, budget, outcome_history, cap, preset_skill_ids)
    scored = []
    for candidate in pool:
        value = relevance(task, vector, candidate)
        if value >= MIN_RELEVANCE:
            scored.append(Selected(candidate, score_candidate(candidate, value, role, outcome_history)))
    scored.sort(key=lambda s: (-s.score, s.candidate.name, s.candidate.skill_version_id))
    chosen, used, skipped = pick_within_caps(scored, budget, cap)
    reasoning = _describe("model", role, project, len(pool), chosen, used, budget, cap, skipped)
    return RouteDecision(chosen, False, used, reasoning)


def _fallback(pool: list[Candidate], role: str, project: str | None, budget: int,
              history: Mapping[str, SkillStats], cap: int, preset_skill_ids: list[str] | None) -> RouteDecision:
    """Deterministic path: preset default Skills (else every eligible Skill) ranked by outcome history."""
    allowed = set(preset_skill_ids) if preset_skill_ids else None
    base = [c for c in pool if allowed is None or c.skill_id in allowed]
    ranked = [Selected(c, round(success_rate(history.get(c.skill_id)), 6))
              for c in sorted(base, key=lambda c: fallback_key(c, history))]
    chosen, used, skipped = pick_within_caps(ranked, budget, cap)
    reasoning = "Routing model unavailable. " + _describe("fallback", role, project, len(base), chosen, used,
                                                          budget, cap, skipped)
    return RouteDecision(chosen, True, used, reasoning)


def load_candidates(db: Session, approved: frozenset[str] | None = None) -> list[Candidate]:
    """Latest version of every enabled, licence-approved Skill. Reads metadata columns only, never the body."""
    allowed = approved if approved is not None else licenses.load_approved()
    newest = (select(func.max(SkillVersion.version)).where(SkillVersion.skill_id == Skill.id)
              .correlate(Skill).scalar_subquery())
    rows = db.execute(
        select(Skill.id, Skill.name, Skill.in_house, Skill.license, SkillVersion.id, SkillVersion.status,
               SkillVersion.frontmatter_json, SkillVersion.body_tokens_estimate, SkillVersion.embedding)
        .join(SkillVersion, SkillVersion.skill_id == Skill.id)
        .where(Skill.enabled.is_(True), SkillVersion.version == newest,
               SkillVersion.status == "active"))
    out = []
    for skill_id, name, in_house, license_id, version_id, status, frontmatter, tokens, embedding in rows:
        if status != "active":
            continue
        if not licenses.is_enableable(in_house, license_id, allowed):
            continue
        out.append(Candidate(skill_id, version_id, name, str(frontmatter.get("description", "")), int(tokens),
                             tuple(embedding or ()), declared_roles(frontmatter)))
    return out


def load_outcome_history(db: Session) -> dict[str, SkillStats]:
    """Per-Skill run count, pass count and mean cost across every recorded Skill_Outcome."""
    passed = func.sum(case((SkillOutcome.quality_gate_passed.is_(True), 1), else_=0).cast(Integer))
    rows = db.execute(
        select(SkillVersion.skill_id, func.count(SkillOutcome.id), passed, func.avg(SkillOutcome.cost_cents))
        .join(SkillActivation, SkillActivation.skill_version_id == SkillVersion.id)
        .join(SkillOutcome, SkillOutcome.skill_activation_id == SkillActivation.id)
        .group_by(SkillVersion.skill_id))
    return {skill_id: SkillStats(int(runs), int(passes or 0), float(avg or 0.0))
            for skill_id, runs, passes, avg in rows}


def route_skills(db: Session, task: str, role: str, project: str | None, budget_tokens: int,
                 outcome_history: Mapping[str, SkillStats] | None = None, max_skills: int = DEFAULT_MAX_SKILLS, *,
                 preset_skill_ids: list[str] | None = None, task_embedder: TaskEmbedder = embed_text,
                 approved: frozenset[str] | None = None) -> RouteDecision:
    """Select Skills for one agent from the stored enabled, licence-approved Skills."""
    history = outcome_history if outcome_history is not None else load_outcome_history(db)
    return select_skills(task, role, project, budget_tokens, history, max_skills, load_candidates(db, approved),
                         preset_skill_ids, task_embedder)


def record_activations(db: Session, attempt_id: str, agent_id: str | None, decision: RouteDecision) -> list[str]:
    """Write one Skill_Activation per selected Skill_Version with the reasoning and fallback flag."""
    ids = []
    for item in decision.selected:
        row = SkillActivation(id=new_id("sac"), attempt_id=attempt_id, agent_id=agent_id,
                              skill_version_id=item.candidate.skill_version_id,
                              reasoning_text=f"{decision.reasoning} Score for {item.candidate.name}: {item.score:.3f}.",
                              used_fallback=decision.used_fallback)
        db.add(row)
        ids.append(row.id)
    db.commit()
    return ids

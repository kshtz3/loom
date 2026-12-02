"""Diligent 13-role SDLC specialist assignment, rulebook selection, and skill routing."""
from collections import Counter
from collections.abc import Mapping, Sequence
import fnmatch
import logging
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from models.project import Project
from models.skill import SkillVersion
from models.work import Task
from orchestrator import compiler
from registry.specialist_roles import SDLC_13_ROLES, get_sdlc_role
from skills import router as skill_router
from skills import swarm_routing

logger = logging.getLogger(__name__)

DEFAULT_SKILL_BUDGET_TOKENS = 4000

ROLE_SIGNAL_KEYWORDS: dict[str, tuple[str, ...]] = {
    "db_migration_owner": ("db", "migration", "migrations", "alembic", "schema", "sqlalchemy", "models", "table", "postgres"),
    "frontend_engineer": ("console", "frontend", "ui", "ux", "react", "typescript", "tsx", "css", "a11y", "accessibility", "sse"),
    "devops_sre": ("infra", "docker", "dockerfile", "compose", "cetusguard", "devops", "sre", "ci", "otel", "telemetry", "backup"),
    "appsec_reviewer": ("appsec", "security", "owasp", "ssrf", "threat", "pentest", "vulnerability", "cve", "mtls", "red-team"),
    "critic_challenger": ("critic", "challenger", "adversarial", "diff review", "code review", "spec audit"),
    "integrity_auditor": ("integrity", "auditor", "anti-mocking", "sonar", "four-gate", "4-gate", "signoff", "evidence"),
    "systems_architect": ("adr", "architect", "architecture", "openapi", "boundary", "boundaries", "contract", "system design", "svs", "brd"),
    "explorer_researcher": ("explore", "research", "discovery", "call-chain", "call chain", "quarantine", "investigate"),
    "qa_engineer": ("test", "tests", "pytest", "qa", "coverage", "property-based", "isolation test", "unit test"),
    "git_integrator": ("git", "merge queue", "rebase", "changelog", "traceability", "doc", "docs", "documentation", "readme"),
    "project_orchestrator": ("orchestrate", "scoping", "delegation", "handoff", "replan", "dag"),
    "global_orchestrator": ("portfolio", "kill switch", "kill-switch", "governance", "quota"),
    "backend_engineer": ("api", "backend", "fastapi", "endpoint", "route", "routes", "service", "gateway", "mcp", "worker", "python"),
}

_READ_ONLY_INTENT_TOKENS = (
    "review", "audit", "threat", "security", "owasp", "ssrf", "pentest",
    "explore", "research", "investigate", "verify", "signoff", "adversarial",
)


def role_for_component(component: str) -> str:
    """Fallback role mapping based solely on component name."""
    comp = (component or "").strip().lower()
    if any(tok in comp for tok in ("db", "migration", "schema", "models")):
        return "db_migration_owner"
    if any(tok in comp for tok in ("console", "frontend", "ui")):
        return "frontend_engineer"
    if any(tok in comp for tok in ("test", "qa")):
        return "qa_engineer"
    if any(tok in comp for tok in ("infra", "docker", "devops")):
        return "devops_sre"
    if any(tok in comp for tok in ("doc", "changelog")):
        return "git_integrator"
    return "backend_engineer"


def _touch_matches_glob(touch: str, pattern: str) -> bool:
    norm_touch = touch.replace("\\", "/").lstrip("./")
    norm_pat = pattern.replace("\\", "/")
    if norm_pat.endswith("/**"):
        prefix = norm_pat[:-3]
        if norm_touch == prefix or norm_touch.startswith(prefix + "/"):
            return True
    if fnmatch.fnmatch(norm_touch, norm_pat):
        return True
    try:
        return PurePosixPath(norm_touch).match(norm_pat)
    except ValueError:
        return False


def _score_role_for_task(
    spec: Mapping[str, Any],
    component: str,
    touches: list[str],
    title_low: str,
    body_low: str,
    read_intent: bool,
) -> tuple[float, list[str]]:
    name = str(spec["name"])
    keywords = ROLE_SIGNAL_KEYWORDS.get(name, ())
    score = 0.0
    reasons: list[str] = []
    globs = [str(g) for g in spec.get("writable_globs") or []]
    matched_globs = [t for t in touches if any(_touch_matches_glob(t, g) for g in globs)]
    if matched_globs:
        score += 6.0
        reasons.append(f"touches={matched_globs[:2]}")
    comp_hits = [kw for kw in keywords if kw in component]
    if comp_hits:
        score += 4.5
        reasons.append(f"component={comp_hits[:2]}")
    title_hits = [kw for kw in keywords if kw in title_low]
    body_hits = [kw for kw in keywords if kw in body_low and kw not in title_hits]
    if title_hits:
        score += 3.0 * min(len(title_hits), 3)
        reasons.append(f"title={title_hits[:2]}")
    if body_hits:
        score += 1.5 * min(len(body_hits), 3)
        reasons.append(f"details={body_hits[:2]}")
    if spec.get("read_only") and not read_intent:
        score -= 4.0
    return score, reasons


def select_sdlc_role_for_task(task: Task, *, svs: Mapping[str, Any] | None = None) -> tuple[str, str]:
    """Diligently select the best `SDLC_13_ROLES` specialist role for `task`."""
    component = (task.component or "").strip().lower()
    touches = [str(t).strip() for t in (task.touches or []) if str(t).strip()]
    title_low = (task.title or "").lower()
    acceptance_text = " ".join(str(a) for a in (task.acceptance or []))
    body_low = f"{task.description or ''} {acceptance_text}".lower()
    if svs and svs.get("security_invariants") and "security" in title_low:
        body_low += " security"
    read_intent = any(tok in f"{title_low} {body_low}" for tok in _READ_ONLY_INTENT_TOKENS)
    best_role = role_for_component(component)
    best_score = 0.1
    best_reasons = [f"component_fallback={component or 'root'}"]
    for spec in SDLC_13_ROLES:
        score, reasons = _score_role_for_task(spec, component, touches, title_low, body_low, read_intent)
        if score > best_score:
            best_score = score
            best_role = str(spec["name"])
            best_reasons = reasons
    return best_role, "; ".join(best_reasons)


def route_task_skills(
    db: Session,
    project: Project,
    task: Task,
    role: str,
) -> tuple[list[dict[str, Any]], bool]:
    """Route verified Skills for `(task, role)` with graceful fallback when DB has no skills."""
    task_text = "\n".join(
        [task.title or "", task.description or "", *(str(a) for a in (task.acceptance or []))]
    ).strip()
    try:
        preset = swarm_routing.select_preset(db, role, project.id)
        budget = int(preset["token_budget"]) if preset else DEFAULT_SKILL_BUDGET_TOKENS
        preset_ids = list(preset["skill_ids"]) if preset else None
        decision = skill_router.route_skills(
            db, task_text, role, project.id, budget, preset_skill_ids=preset_ids
        )
    except (SQLAlchemyError, OSError, skill_router.RoutingModelUnavailable) as exc:
        logger.warning("skill routing unavailable for task %s (%s); continuing without skills", task.id, exc)
        return [], True
    if not decision.selected:
        return [], decision.used_fallback
    versions = {
        row.id: row
        for row in db.scalars(select(SkillVersion).where(SkillVersion.id.in_(decision.skill_version_ids)))
    }
    routed: list[dict[str, Any]] = []
    for item in decision.selected:
        ver = versions.get(item.candidate.skill_version_id)
        routed.append({
            "skill_id": item.candidate.skill_id,
            "skill_version_id": item.candidate.skill_version_id,
            "name": item.candidate.name,
            "description": item.candidate.description,
            "checksum": ver.checksum if ver else "",
            "body": ver.body_text if ver else "",
            "score": item.score,
        })
    return routed, decision.used_fallback


def rulebooks_for_role(role: str, loom_rules: Sequence[Mapping[str, str]]) -> list[str]:
    """Combine SDLC role mandatory rulebooks with applicable non-branding Loom rules."""
    spec = get_sdlc_role(role)
    books = list(spec.get("mandatory_rulebooks", [])) if spec else []
    for rule in loom_rules:
        trigger = str(rule.get("trigger", "")).lower()
        if trigger in ("always_on", "model_decision", "glob"):
            label = f"{rule.get('name', 'rule')} ({rule.get('source', '.agents/rules')})"
            if label not in books:
                books.append(label)
    return compiler.filter_non_branding_rules(books)


def build_role_allocations(assignments: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate per-role counts, model presets, and routed skills for PlanVersion."""
    counts = Counter(str(item.get("role", "backend_engineer")) for item in assignments)
    skills_by_role: dict[str, list[str]] = {}
    for item in assignments:
        role = str(item.get("role", "backend_engineer"))
        bucket = skills_by_role.setdefault(role, [])
        for sk in item.get("skills") or []:
            name = str(sk.get("name", ""))
            if name and name not in bucket:
                bucket.append(name)
    allocations: list[dict[str, Any]] = []
    for role, count in sorted(counts.items()):
        spec = get_sdlc_role(role) or {}
        allocations.append({
            "role": role,
            "count": count,
            "model_preset": spec.get("default_model_preset", "coding"),
            "skills": skills_by_role.get(role, []),
        })
    return allocations

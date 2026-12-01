"""Mission planning: the model proposes tasks, Loom validates and creates them."""
from collections.abc import Sequence
import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lib.exceptions import ValidationFailed
from lib.schemas import TaskIn
from lib.timeutil import new_id
from models.comms import Decision
from models.project import Project
from models.work import Mission, PlanVersion, Task
from orchestrator import compiler, context, llm, policy
from services import events, scope, settings_store, tasks

logger = logging.getLogger(__name__)

PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "tasks": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "component": {"type": "string"},
                "touches": {"type": "array", "items": {"type": "string"}},
                "description": {"type": "string"},
                "acceptance": {"type": "array", "items": {"type": "string"}},
                "depends_on": {"type": "array", "items": {"type": "integer"}},
                "priority": {"type": "integer"},
            },
            "required": ["title", "component", "touches", "description", "acceptance"],
        }},
    },
    "required": ["summary", "tasks"],
}


def _role_for_component(component: str) -> str:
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


def compile_task_assignment(
    project: Project,
    task: Task,
    *,
    role: str | None = None,
    parent_permissions: compiler.PermissionSet | None = None,
    skills: Sequence[dict[str, Any]] | None = None,
    untrusted_context: str = "",
) -> compiler.CompiledAssignment:
    """Compile a 5-tier assignment + policy_hash for a Task using the 13-role SDLC matrix."""
    resolved_role = role or _role_for_component(task.component or "")
    touches = scope.effective_touches(task.touches or [], task.component)
    perms = compiler.permissions_for_sdlc_role(resolved_role, touches=touches)
    return compiler.compile_assignment(
        project,
        task,
        perms,
        parent_permissions=parent_permissions,
        skills=skills,
        untrusted_context=untrusted_context,
        role=resolved_role,
    )


def compile_plan_assignments(
    db: Session,
    mission: Mission,
    task_ids: list[str],
) -> list[dict[str, Any]]:
    """Compile 5-tier assignments and policy hashes for every task created by a plan."""
    project = db.get(Project, mission.project_id) or Project(
        id=mission.project_id,
        name=mission.project_id,
        root_path=".",
        quality_rules=[],
    )
    compiled_rows: list[dict[str, Any]] = []
    for task_id in task_ids:
        task = db.get(Task, task_id)
        if task is None:
            continue
        role = _role_for_component(task.component or "")
        compiled = compile_task_assignment(project, task, role=role)
        compiled_rows.append(
            {
                "task_id": task.id,
                "role": role,
                "policy_hash": compiled.policy_hash,
                "tiers": list(compiled.tiers.keys()),
            }
        )
    return compiled_rows


def build_messages(project: Project, goal: str, ctx: dict[str, Any], max_tasks: int,
                   extra: str = "") -> list[dict[str, str]]:
    """Build planning messages backed by the 5-tier assignment compiler (excluding Loom branding)."""
    clean_rules = compiler.filter_non_branding_rules(project.quality_rules or [])
    rules = "\n".join(f"- {r}" for r in clean_rules) or "- (none declared)"
    plan_task = Task(
        id=f"plan-{project.id}"[:32],
        project_id=project.id,
        title="Mission plan",
        component="root",
        touches=["."],
        description=goal,
        acceptance=["Dependency-ordered task DAG passes validation"],
    )
    compiled = compiler.compile_assignment(
        project,
        plan_task,
        compiler.permissions_for_sdlc_role("project_orchestrator"),
        untrusted_context=context.render(ctx),
        role="project_orchestrator",
    )
    user = (
        f"Project: {project.name}\nRepository root: {project.root_path}\n\n"
        f"{compiled.tiers['tier_2_permissions']}\n\n"
        f"GOAL:\n{goal}\n\n{extra}\n\nQuality rules every task must respect:\n{rules}\n\n"
        f"{policy.PLAN_RULES.format(max_tasks=max_tasks)}\n\n"
        f"{compiled.tiers['tier_5_untrusted']}\n\nReturn the plan as JSON."
    )
    return [{"role": "system", "content": policy.POLICY}, {"role": "user", "content": user}]


def _as_list(value: Any) -> list[Any]:
    """Model output is untrusted: anything that is not a list counts as an empty list."""
    return value if isinstance(value, list) else []


def _priority(value: Any) -> int:
    """Integer priority clamped to 1..5; bools, non-integers and 0 or None become 3."""
    if isinstance(value, bool) or not isinstance(value, int):
        return 3
    return min(5, max(1, value or 3))


def _check_component(component: str, comps: set[str]) -> str:
    """Empty when the component is `root` or a known, safe component; else the rejection cause."""
    if component == "root":
        return ""
    if component not in comps:
        return f"unknown component '{component}'"
    if not scope.is_safe(component):
        return f"unsafe component '{component}'"
    return ""


def _validate_item(item: dict[str, Any], index: int, comps: set[str]) -> tuple[dict[str, Any] | None, str]:
    title = str(item.get("title", "")).strip()
    if len(title) < 3:
        return None, f"task {index}: missing title"
    component = scope.normalize(str(item.get("component", "root"))) or "root"
    cause = _check_component(component, comps)
    if cause:
        return None, f"task {index} '{title}': {cause}"
    raw = [str(t) for t in _as_list(item.get("touches"))]
    touches = [scope.normalize(t) for t in raw if scope.normalize(t)]
    if any(not scope.is_safe(t) for t in raw + touches):
        return None, f"task {index} '{title}': unsafe touches {raw}"
    if component != "root":
        touches = [t for t in touches if t == component or t.startswith(component + "/")] or [component]
    deps = [d for d in _as_list(item.get("depends_on"))
            if isinstance(d, int) and not isinstance(d, bool) and 0 <= d < index]
    acceptance = [str(a).strip() for a in _as_list(item.get("acceptance")) if str(a).strip()]
    return {
        "title": title[:240], "component": component, "touches": touches,
        "description": str(item.get("description", "")).strip(),
        "acceptance": acceptance or ["Change is verified and documented in the task result"],
        "depends_on": deps, "priority": _priority(item.get("priority")),
    }, ""


def validate_plan(data: dict[str, Any], comps: list[str], max_tasks: int) -> tuple[list[dict], list[str]]:
    accepted: list[dict] = []
    rejected: list[str] = []
    index_map: dict[int, int] = {}
    items = _as_list(data.get("tasks")) if isinstance(data, dict) else []
    for index, item in enumerate(items[: max_tasks * 2]):
        if len(accepted) >= max_tasks:
            rejected.append(f"task {index}: exceeds max_plan_tasks {max_tasks}")
            continue
        clean, reason = _validate_item(item if isinstance(item, dict) else {}, index, set(comps))
        if clean is None:
            rejected.append(reason)
            continue
        clean["depends_on"] = [index_map[d] for d in clean["depends_on"] if d in index_map]
        index_map[index] = len(accepted)
        accepted.append(clean)
    return accepted, rejected


def create_tasks(db: Session, mission: Mission, accepted: list[dict], actor: str) -> list[str]:
    created: list[str] = []
    for item in accepted:
        deps = [created[i] for i in item["depends_on"] if i < len(created)]
        row = tasks.create(db, TaskIn(
            project_id=mission.project_id, mission_id=mission.id, title=item["title"],
            description=item["description"], acceptance=item["acceptance"],
            component=item["component"], touches=item["touches"], depends_on=deps,
            priority=item["priority"]), actor=actor, commit=False)
        created.append(row.id)
    return created


def record_decision(db: Session, mission: Mission, kind: str, result: llm.LLMResult | None,
                    output: dict[str, Any], accepted: list[dict], rejected: list[str], error: str = "") -> None:
    db.add(Decision(id=new_id("d"), project_id=mission.project_id, kind=kind,
                    model=result.model if result else "", latency_ms=result.latency_ms if result else 0,
                    summary=str(output.get("summary", ""))[:2000], output=output,
                    accepted=[a["title"] for a in accepted], rejected=rejected, error=error))


def plan(project: Project, goal: str, model: str, max_tasks: int, timeout: int,
         extra: str = "") -> tuple[dict[str, Any], llm.LLMResult, list[str]]:
    """Run inference outside any DB transaction. Returns raw output, result, components."""
    ctx = context.build(project)
    messages = build_messages(project, goal, ctx, max_tasks, extra)
    data, result = llm.chat_json(model, messages, PLAN_SCHEMA, timeout=timeout, project_id=project.id)
    return data, result, ctx.get("components", [])


def apply_plan(db: Session, mission: Mission, data: dict[str, Any], result: llm.LLMResult,
               comps: list[str], kind: str) -> int:
    if mission.status == "cancelled":
        events.record(db, "mission.late_plan_discarded", f"Discarded late {kind} output for cancelled mission",
                      actor="orchestrator", project_id=mission.project_id, data={"mission_id": mission.id})
        return 0
    max_tasks = int(settings_store.get(db, "max_plan_tasks"))
    accepted, rejected = validate_plan(data, comps, max_tasks)
    record_decision(db, mission, kind, result, data, accepted, rejected)
    if not accepted:
        raise ValidationFailed("plan contained no valid tasks: " + "; ".join(rejected)[:500])
    ids = create_tasks(db, mission, accepted, actor="orchestrator")
    assignments = compile_plan_assignments(db, mission, ids)
    policy_hashes = [item["policy_hash"] for item in assignments]
    plan_doc = dict(mission.plan or {})
    plan_doc.setdefault("rounds", []).append(
        {
            "kind": kind,
            "summary": data.get("summary", ""),
            "task_ids": ids,
            "rejected": rejected,
            "assignments": assignments,
            "policy_hashes": policy_hashes,
        }
    )
    mission.plan = plan_doc
    if kind == "plan":
        mission.summary = str(data.get("summary", ""))[:4000]
    next_ver = int(
        db.scalar(select(func.coalesce(func.max(PlanVersion.version), 0)).where(PlanVersion.mission_id == mission.id)) or 0
    ) + 1
    db.add(PlanVersion(
        id=new_id("pv"),
        mission_id=mission.id,
        project_id=mission.project_id,
        version=next_ver,
        model=result.model if result else "",
        inputs_summary=f"kind={kind}, components={len(comps)}, accepted={len(ids)}, rejected={len(rejected)}",
        plan_json={
            "summary": data.get("summary", ""),
            "task_ids": ids,
            "rejected": rejected,
            "assignments": assignments,
            "policy_hashes": policy_hashes,
        },
        rationale=str(data.get("summary", ""))[:2000],
    ))
    events.record(db, f"mission.{kind}", f"Orchestrator {kind}: {len(ids)} tasks, {len(rejected)} rejected",
                  actor="orchestrator", project_id=mission.project_id, data={"mission_id": mission.id})
    return len(ids)

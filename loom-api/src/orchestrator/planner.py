"""Mission planning: Loom rules -> BRD -> SRS -> SVS -> Task DAG -> diligent SDLC role & skill assignment."""
from collections.abc import Callable, Mapping, Sequence
import json
import logging
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lib.exceptions import ValidationFailed
from lib.schemas import TaskIn
from lib.timeutil import new_id
from models.comms import Decision
from models.project import Project
from models.work import Mission, PlanVersion, Task
from orchestrator import compiler, context, llm, policy, role_assignment, specs_pipeline
from orchestrator.role_assignment import select_sdlc_role_for_task
from services import events, scope, settings_store, tasks

logger = logging.getLogger(__name__)

_role_for_component = role_assignment.role_for_component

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


def compile_task_assignment(
    project: Project,
    task: Task,
    *,
    role: str | None = None,
    parent_permissions: compiler.PermissionSet | None = None,
    skills: Sequence[dict[str, Any]] | None = None,
    role_rulebooks: Sequence[str] | None = None,
    untrusted_context: str = "",
) -> compiler.CompiledAssignment:
    """Compile a 5-tier assignment + policy_hash for a Task using the 13-role SDLC matrix."""
    resolved_role = role or select_sdlc_role_for_task(task)[0]
    touches = scope.effective_touches(task.touches or [], task.component)
    perms = compiler.permissions_for_sdlc_role(resolved_role, touches=touches)
    return compiler.compile_assignment(
        project,
        task,
        perms,
        parent_permissions=parent_permissions,
        skills=skills,
        role_rulebooks=role_rulebooks,
        untrusted_context=untrusted_context,
        role=resolved_role,
    )


def compile_plan_assignments(
    db: Session,
    mission: Mission,
    task_ids: list[str],
    *,
    loom_rules: Sequence[Mapping[str, str]] | None = None,
    svs: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Diligently assign SDLC roles, route skills, and compile 5-tier assignments per task."""
    project = db.get(Project, mission.project_id) or Project(
        id=mission.project_id,
        name=mission.project_id,
        root_path=".",
        quality_rules=[],
    )
    active_rules = list(loom_rules) if loom_rules is not None else specs_pipeline.load_loom_rules()
    compiled_rows: list[dict[str, Any]] = []
    for task_id in task_ids:
        task = db.get(Task, task_id)
        if task is None:
            continue
        role, role_reason = select_sdlc_role_for_task(task, svs=svs)
        routed_skills, used_fallback = role_assignment.route_task_skills(db, project, task, role)
        role_rulebooks = role_assignment.rulebooks_for_role(role, active_rules)
        compiled = compile_task_assignment(
            project,
            task,
            role=role,
            skills=routed_skills,
            role_rulebooks=role_rulebooks,
        )
        compiled_rows.append({
            "task_id": task.id,
            "role": role,
            "role_reason": role_reason,
            "rulebooks": role_rulebooks,
            "skills": [
                {
                    "skill_id": s.get("skill_id", ""),
                    "skill_version_id": s.get("skill_version_id", ""),
                    "name": s["name"],
                    "checksum": s["checksum"],
                }
                for s in routed_skills
            ],
            "skill_routing_fallback": used_fallback,
            "policy_hash": compiled.policy_hash,
            "tiers": list(compiled.tiers.keys()),
        })
    return compiled_rows


def build_messages(
    project: Project,
    goal: str,
    ctx: dict[str, Any],
    max_tasks: int,
    extra: str = "",
    *,
    brd: Mapping[str, Any] | None = None,
    srs: Mapping[str, Any] | None = None,
    svs: Mapping[str, Any] | None = None,
    rules_summary: str = "",
) -> list[dict[str, str]]:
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
    spec_sections: list[str] = []
    if rules_summary:
        spec_sections.append(f"Loom Rules Summary:\n{rules_summary}")
    if brd:
        spec_sections.append(f"Approved BRD:\n{json.dumps(dict(brd), indent=2, default=str)[:2500]}")
    if srs:
        spec_sections.append(f"Approved SRS:\n{json.dumps(dict(srs), indent=2, default=str)[:2500]}")
    if svs:
        spec_sections.append(f"Approved SVS:\n{json.dumps(dict(svs), indent=2, default=str)[:2500]}")
    spec_block = ("\n\n" + "\n\n".join(spec_sections)) if spec_sections else ""
    user = (
        f"Project: {project.name}\nRepository root: {project.root_path}\n\n"
        f"{compiled.tiers['tier_2_permissions']}\n\n"
        f"GOAL:\n{goal}{spec_block}\n\n{extra}\n\nQuality rules every task must respect:\n{rules}\n\n"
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


def _make_llm_caller(
    model: str,
    timeout: int,
    project_id: str,
) -> Callable[[list[dict[str, str]], dict[str, Any]], dict[str, Any]]:
    def _call(messages: list[dict[str, str]], schema: dict[str, Any]) -> dict[str, Any]:
        payload, _ = llm.chat_json(model, messages, schema, timeout=timeout, project_id=project_id)
        return payload
    return _call


def plan(
    project: Project,
    goal: str,
    model: str,
    max_tasks: int,
    timeout: int,
    extra: str = "",
    *,
    repo_root: Path | None = None,
) -> tuple[dict[str, Any], llm.LLMResult, list[str]]:
    """Run Loom Rules -> BRD -> SRS -> SVS -> Task DAG inference outside any DB transaction."""
    ctx = context.build(project)
    loom_rules = specs_pipeline.load_loom_rules(repo_root)
    rules_summary = specs_pipeline.summarize_rules(loom_rules)
    spec_llm = _make_llm_caller(model, timeout, project.id)
    brd = specs_pipeline.generate_brd(goal, ctx, rules_summary, llm_fn=spec_llm)
    srs = specs_pipeline.generate_srs(goal, brd, ctx, rules_summary, llm_fn=spec_llm)
    svs = specs_pipeline.generate_svs(goal, brd, srs, ctx, rules_summary, llm_fn=spec_llm)
    messages = build_messages(
        project, goal, ctx, max_tasks, extra, brd=brd, srs=srs, svs=svs, rules_summary=rules_summary
    )
    data, result = llm.chat_json(model, messages, PLAN_SCHEMA, timeout=timeout, project_id=project.id)
    if isinstance(data, dict):
        data = {
            **data,
            "brd": brd,
            "srs": srs,
            "svs": svs,
            "loom_rules_applied": [r["name"] for r in loom_rules],
        }
    return data, result, ctx.get("components", [])


def _resolve_specs_for_apply(
    db: Session,
    mission: Mission,
    data: dict[str, Any],
    comps: list[str],
    repo_root: Path | None,
) -> tuple[list[dict[str, str]], list[str], dict[str, Any], dict[str, Any], dict[str, Any]]:
    loom_rules = specs_pipeline.load_loom_rules(repo_root)
    rules_summary = specs_pipeline.summarize_rules(loom_rules)
    project = db.get(Project, mission.project_id)
    ctx_payload = {"components": comps, "summary": project.description if project else ""}
    raw_applied = data.get("loom_rules_applied") if isinstance(data, dict) else None
    applied = [str(x) for x in raw_applied] if isinstance(raw_applied, list) else [r["name"] for r in loom_rules]
    raw_brd = data.get("brd") if isinstance(data, dict) else None
    brd = (
        dict(raw_brd)
        if isinstance(raw_brd, Mapping) and raw_brd.get("problem_statement")
        else specs_pipeline.generate_brd(mission.goal, ctx_payload, rules_summary)
    )
    raw_srs = data.get("srs") if isinstance(data, dict) else None
    srs = (
        dict(raw_srs)
        if isinstance(raw_srs, Mapping) and raw_srs.get("recommended_tech_stack")
        else specs_pipeline.generate_srs(mission.goal, brd, ctx_payload, rules_summary)
    )
    raw_svs = data.get("svs") if isinstance(data, dict) else None
    svs = (
        dict(raw_svs)
        if isinstance(raw_svs, Mapping) and raw_svs.get("verification_matrix")
        else specs_pipeline.generate_svs(mission.goal, brd, srs, ctx_payload, rules_summary)
    )
    return loom_rules, applied, brd, srs, svs


def apply_plan(
    db: Session,
    mission: Mission,
    data: dict[str, Any],
    result: llm.LLMResult,
    comps: list[str],
    kind: str,
    *,
    repo_root: Path | None = None,
) -> int:
    """Validate and persist Rules -> BRD -> SRS -> SVS -> Tasks, assignments, and PlanVersion."""
    if mission.status == "cancelled":
        events.record(db, "mission.late_plan_discarded", f"Discarded late {kind} output for cancelled mission",
                      actor="orchestrator", project_id=mission.project_id, data={"mission_id": mission.id})
        return 0
    loom_rules, applied_rules, brd, srs, svs = _resolve_specs_for_apply(db, mission, data, comps, repo_root)
    max_tasks = int(settings_store.get(db, "max_plan_tasks"))
    accepted, rejected = validate_plan(data, comps, max_tasks)
    record_decision(db, mission, kind, result, data, accepted, rejected)
    if not accepted:
        raise ValidationFailed("plan contained no valid tasks: " + "; ".join(rejected)[:500])
    ids = create_tasks(db, mission, accepted, actor="orchestrator")
    assignments = compile_plan_assignments(db, mission, ids, loom_rules=loom_rules, svs=svs)
    policy_hashes = [item["policy_hash"] for item in assignments]
    role_allocations = role_assignment.build_role_allocations(assignments)
    plan_doc = dict(mission.plan or {})
    plan_doc["brd"] = brd
    plan_doc["srs"] = srs
    plan_doc["svs"] = svs
    plan_doc["loom_rules_applied"] = applied_rules
    plan_doc.setdefault("rounds", []).append({
        "kind": kind, "summary": data.get("summary", ""), "task_ids": ids,
        "rejected": rejected, "assignments": assignments, "policy_hashes": policy_hashes,
        "role_allocations": role_allocations,
    })
    mission.plan = plan_doc
    if kind == "plan":
        mission.summary = str(data.get("summary", ""))[:4000]
    next_ver = int(
        db.scalar(select(func.coalesce(func.max(PlanVersion.version), 0)).where(PlanVersion.mission_id == mission.id)) or 0
    ) + 1
    db.add(PlanVersion(
        id=new_id("pv"), mission_id=mission.id, project_id=mission.project_id, version=next_ver,
        model=result.model if result else "",
        inputs_summary=(
            f"kind={kind}, components={len(comps)}, accepted={len(ids)}, "
            f"rejected={len(rejected)}, rules={len(applied_rules)}"
        ),
        plan_json={
            "summary": data.get("summary", ""), "brd": brd, "srs": srs, "svs": svs,
            "loom_rules_applied": applied_rules, "task_ids": ids, "rejected": rejected,
            "assignments": assignments, "policy_hashes": policy_hashes, "role_allocations": role_allocations,
        },
        rationale=str(data.get("summary", ""))[:2000],
    ))
    events.record(db, f"mission.{kind}", f"Orchestrator {kind}: {len(ids)} tasks, {len(rejected)} rejected",
                  actor="orchestrator", project_id=mission.project_id, data={"mission_id": mission.id})
    return len(ids)

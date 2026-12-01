"""Mission submission, progress and completion monitoring."""
from collections import Counter, defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.exceptions import NotFoundError
from lib.schemas import MissionIn, ProjectPatch
from services.serialize import mission_json, run_json, task_json
from lib.timeutil import iso, new_id
from models.run import Run
from models.work import Mission, PlanVersion, Task
from rbac import accounts
from services import events, projects, settings_store, tasks
from workflow import checkpoints


def submit(db: Session, data: MissionIn, actor: str = "operator") -> dict:
    project = projects.get(db, data.project_id)
    row = Mission(id=new_id("m"), project_id=project.id, goal=data.goal, status="planning")
    db.add(row)
    events.record(db, "mission.submitted", f"Mission submitted for {project.name}: {data.goal[:160]}",
                  actor=actor, project_id=project.id, data={"mission_id": row.id})
    db.commit()
    if data.autostart and not project.autonomous:
        projects.update(db, project.id, ProjectPatch(autonomous=True), actor=actor)
    return mission_json(row)


def get(db: Session, mission_id: str) -> Mission:
    row = db.get(Mission, mission_id)
    if row is None:
        raise NotFoundError(f"mission {mission_id} not found")
    return row


def detail(db: Session, mission_id: str) -> dict[str, Any]:
    row = get(db, mission_id)
    items = list(db.scalars(select(Task).where(Task.mission_id == row.id).order_by(Task.priority, Task.created_at)))
    ids = [t.id for t in items]
    live = list(db.scalars(select(Run).where(Run.task_id.in_(ids), Run.status.in_(("queued", "claimed", "running"))))) if ids else []
    by_component: dict[str, Counter] = defaultdict(Counter)
    by_agent: dict[str, Counter] = defaultdict(Counter)
    for t in items:
        by_component[t.component or "root"][t.status] += 1
        by_agent[t.assigned_agent_name or "unassigned"][t.status] += 1
    totals = Counter(t.status for t in items)
    done = totals.get("done", 0)
    return {
        **mission_json(row), "tasks": [task_json(t) for t in items],
        "progress": {"total": len(items), "done": done,
                     "percent": round(100 * done / len(items)) if items else 0, "by_status": dict(totals)},
        "by_component": {k: dict(v) for k, v in sorted(by_component.items())},
        "by_agent": {k: dict(v) for k, v in sorted(by_agent.items())},
        "blockers": [task_json(t) for t in items if t.status in ("failed", "blocked")],
        "active_runs": [run_json(r) for r in live],
    }


def plan_versions(db: Session, mission_id: str) -> list[dict[str, Any]]:
    """Plan iterations of one mission, oldest first, for the cockpit's trajectory view."""
    row = get(db, mission_id)
    query = select(PlanVersion).where(PlanVersion.mission_id == row.id, PlanVersion.project_id == row.project_id)
    return [{"id": p.id, "version": p.version, "model": p.model, "inputs_summary": p.inputs_summary,
             "rationale": p.rationale, "plan": p.plan_json or {}, "created_at": iso(p.created_at)}
            for p in db.scalars(query.order_by(PlanVersion.version))]


def roster(db: Session, mission_id: str) -> dict[str, Any]:
    """Specialist role allocations of the latest plan version, plus the mission's assigned agents."""
    row = get(db, mission_id)
    latest = db.scalar(select(PlanVersion).where(PlanVersion.mission_id == row.id)
                       .order_by(PlanVersion.version.desc()).limit(1))
    plan = (latest.plan_json or {}) if latest is not None else {}
    names = db.scalars(select(Task.assigned_agent_name).where(Task.mission_id == row.id,
                                                              Task.assigned_agent_name != "").distinct())
    return {"mission_id": row.id, "plan_version": latest.version if latest is not None else None,
            "role_allocations": plan.get("role_allocations", []), "swarm_plan": plan.get("swarm_plan"),
            "assigned_agents": sorted(names)}


def list_missions(db: Session, project_id: str | None, allowed: set[str] | None = None) -> list[dict]:
    query = select(Mission).order_by(Mission.created_at.desc()).limit(100)
    query = accounts.restrict(query, Mission.project_id, allowed)
    if project_id:
        query = query.where(Mission.project_id == project_id)
    return [mission_json(m) for m in db.scalars(query)]


def cancel(db: Session, mission_id: str, actor: str = "operator") -> dict:
    """Mark the mission cancelled first, under its row lock, so a plan result that arrives later is discarded."""
    get(db, mission_id)
    row = db.get(Mission, mission_id, with_for_update=True)
    row.status = "cancelled"
    checkpoints.cancel(db, checkpoints.MISSION, row.id, actor)
    events.record(db, "mission.cancelled", "Mission cancelled", actor=actor, project_id=row.project_id)
    db.commit()
    for task in db.scalars(select(Task).where(Task.mission_id == row.id, Task.status.in_(tasks.OPEN))).all():
        tasks.cancel(db, task.id, actor)
    return mission_json(row)


def monitor(db: Session) -> str:
    """Close finished missions or send them back for replanning."""
    max_replans = int(settings_store.get(db, "max_replans"))
    closed = replanned = 0
    for row in db.scalars(select(Mission).where(Mission.status == "running")):
        items = list(db.scalars(select(Task).where(Task.mission_id == row.id)))
        if not items or any(t.status not in tasks.TERMINAL for t in items):
            continue
        failed = [t for t in items if t.status == "failed"]
        if failed and row.replans < max_replans:
            row.status = "replanning"
            replanned += 1
            continue
        row.status = "completed" if not failed else "completed_partial"
        done = sum(1 for t in items if t.status == "done")
        events.record(db, "mission.completed", f"Mission finished: {done}/{len(items)} tasks done",
                      actor="orchestrator", project_id=row.project_id, data={"mission_id": row.id})
        closed += 1
    db.commit()
    return f"closed={closed} replanning={replanned}"

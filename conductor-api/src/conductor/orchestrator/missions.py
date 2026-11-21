"""Mission submission, progress and completion monitoring."""
from collections import Counter, defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from conductor.lib.exceptions import NotFoundError
from conductor.lib.schemas import MissionIn, ProjectPatch
from conductor.lib.serialize import mission_json, run_json, task_json
from conductor.lib.timeutil import new_id
from conductor.models import Mission, Run, Task
from conductor.services import events, projects, settings_store, tasks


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


def list_missions(db: Session, project_id: str | None) -> list[dict]:
    query = select(Mission).order_by(Mission.created_at.desc()).limit(100)
    if project_id:
        query = query.where(Mission.project_id == project_id)
    return [mission_json(m) for m in db.scalars(query)]


def cancel(db: Session, mission_id: str, actor: str = "operator") -> dict:
    row = get(db, mission_id)
    for task in db.scalars(select(Task).where(Task.mission_id == row.id, Task.status.in_(tasks.OPEN))):
        tasks.cancel(db, task.id, actor)
    row.status = "cancelled"
    events.record(db, "mission.cancelled", "Mission cancelled", actor=actor, project_id=row.project_id)
    db.commit()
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
        row.status = "completed" if not failed else "completed_with_failures"
        done = sum(1 for t in items if t.status == "done")
        events.record(db, "mission.completed", f"Mission finished: {done}/{len(items)} tasks done",
                      actor="orchestrator", project_id=row.project_id, data={"mission_id": row.id})
        closed += 1
    db.commit()
    return f"closed={closed} replanning={replanned}"

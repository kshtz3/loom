"""Task lifecycle: creation, claiming by IDE agents, progress and completion."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from conductor.lib.exceptions import ConflictError, NotFoundError, ScopeViolation, ValidationFailed
from conductor.lib.schemas import TaskIn, TaskPatch
from conductor.lib.serialize import task_json
from conductor.lib.timeutil import new_id
from conductor.models import Project, Run, Task
from conductor.services import agents, events, projects, scope, settings_store

OPEN = ("ready", "assigned", "running", "review", "blocked")
BUSY = ("assigned", "running", "review")
TERMINAL = ("done", "failed", "cancelled")


def get(db: Session, task_id: str) -> Task:
    row = db.get(Task, task_id)
    if row is None:
        raise NotFoundError(f"task {task_id} not found")
    return row


def list_tasks(db: Session, project_id: str | None = None, status: str | None = None,
               agent_id: str | None = None, mission_id: str | None = None, limit: int = 500) -> list[dict]:
    query = select(Task).order_by(Task.priority, Task.created_at).limit(min(limit, 2000))
    if project_id:
        query = query.where(Task.project_id == project_id)
    if status:
        query = query.where(Task.status.in_(status.split(",")))
    if agent_id:
        query = query.where(Task.assigned_agent_id == agent_id)
    if mission_id:
        query = query.where(Task.mission_id == mission_id)
    return [task_json(t) for t in db.scalars(query)]


def _validate_paths(paths: list[str]) -> list[str]:
    bad = [p for p in paths if not scope.is_safe(p)]
    if bad:
        raise ValidationFailed(f"touches must be repository-relative paths: {bad}")
    return [scope.normalize(p) for p in paths if scope.normalize(p)]


def create(db: Session, data: TaskIn, actor: str = "operator", commit: bool = True) -> Task:
    if db.get(Project, data.project_id) is None:
        raise ValidationFailed(f"project {data.project_id} not found")
    for dep in data.depends_on:
        dep_row = db.get(Task, dep)
        if dep_row is None or dep_row.project_id != data.project_id:
            raise ValidationFailed(f"dependency {dep} is not a task of {data.project_id}")
    row = Task(id=new_id("t"), project_id=data.project_id, mission_id=data.mission_id,
               parent_id=data.parent_id, title=data.title, description=data.description,
               acceptance=data.acceptance, component=scope.normalize(data.component),
               touches=_validate_paths(data.touches), depends_on=data.depends_on,
               priority=data.priority, status="ready", created_by=actor,
               max_attempts=int(settings_store.get(db, "max_task_attempts")))
    db.add(row)
    db.flush()
    events.record(db, "task.created", f"Task created: {row.title}", actor=actor,
                  project_id=row.project_id, data={"task_id": row.id})
    if commit:
        db.commit()
    return row


def update(db: Session, task_id: str, patch: TaskPatch, actor: str = "operator") -> dict:
    row = get(db, task_id)
    changes = patch.model_dump(exclude_none=True)
    if "touches" in changes:
        changes["touches"] = _validate_paths(changes["touches"])
    for key, value in changes.items():
        setattr(row, key, value)
    events.record(db, "task.updated", f"Task updated: {row.title}", actor=actor, project_id=row.project_id)
    db.commit()
    return task_json(row)


def deps_done(db: Session, task: Task) -> bool:
    for dep in task.depends_on or []:
        dep_row = db.get(Task, dep)
        if dep_row is not None and dep_row.status != "done":
            return False
    return True


def busy_conflict(db: Session, task: Task) -> Task | None:
    """Another in-flight task of the same project whose touches overlap this one."""
    mine = scope.effective_touches(task.touches or [], task.component)
    query = select(Task).where(Task.project_id == task.project_id, Task.status.in_(BUSY), Task.id != task.id)
    for other in db.scalars(query):
        if scope.overlap(mine, scope.effective_touches(other.touches or [], other.component)):
            return other
    return None


def set_status(db: Session, task: Task, status: str, actor: str, note: str = "") -> None:
    previous, task.status = task.status, status
    summary = f"{task.title}: {previous} -> {status}" + (f" ({note[:120]})" if note else "")
    events.record(db, "task.status", summary, actor=actor, project_id=task.project_id,
                  data={"task_id": task.id, "from": previous, "to": status})


def cancel(db: Session, task_id: str, actor: str = "operator") -> dict:
    row = get(db, task_id)
    for run in db.scalars(select(Run).where(Run.task_id == row.id, Run.status.in_(agents.ACTIVE_RUN))):
        run.status, run.error = "cancelled", "task cancelled"
    set_status(db, row, "cancelled", actor)
    db.commit()
    return task_json(row)


def retry(db: Session, task_id: str, actor: str = "operator") -> dict:
    row = get(db, task_id)
    if row.status not in ("failed", "blocked", "cancelled"):
        raise ConflictError(f"task is {row.status}; only failed, blocked or cancelled tasks can be retried")
    row.attempts, row.review_verdict = 0, ""
    row.assigned_agent_id = None
    set_status(db, row, "ready", actor, "retry requested")
    db.commit()
    return task_json(row)


def claim(db: Session, task_id: str, agent_id: str) -> dict:
    """An IDE agent takes a task through MCP."""
    row = get(db, task_id)
    agent = agents.get(db, agent_id)
    if not projects.is_authorized(db, row.project_id, agent_id):
        raise ScopeViolation(f"{agent.display_name} is not authorized for project {row.project_id}")
    if row.status not in ("ready", "assigned"):
        raise ConflictError(f"task is {row.status}")
    if row.assigned_agent_id and row.assigned_agent_id != agent_id:
        raise ConflictError("task is assigned to another agent")
    if not deps_done(db, row):
        raise ConflictError("task dependencies are not done")
    other = busy_conflict(db, row)
    if other is not None:
        raise ConflictError(f"touches overlap with in-flight task {other.id}: {other.title}")
    row.assigned_agent_id, row.assigned_agent_name = agent.id, agent.display_name
    row.attempts += 1
    set_status(db, row, "running", agent.id, "claimed through MCP")
    agents.touch(db, agent.id, "working", f"working on {row.title[:80]}")
    db.commit()
    return task_json(row)


def progress(db: Session, task_id: str, agent_id: str, note: str) -> dict:
    row = get(db, task_id)
    if row.assigned_agent_id != agent_id:
        raise ScopeViolation("only the assigned agent can report progress")
    agents.touch(db, agent_id)
    events.record(db, "task.progress", f"{row.title}: {note[:300]}", actor=agent_id, project_id=row.project_id)
    db.commit()
    return task_json(row)


def complete(db: Session, task_id: str, agent_id: str, result: str, success: bool) -> dict:
    """An IDE agent reports the outcome of a claimed task."""
    from conductor.orchestrator import lifecycle

    row = get(db, task_id)
    if row.assigned_agent_id != agent_id or row.status != "running":
        raise ConflictError("task is not running under this agent")
    agents.touch(db, agent_id, "idle", "task reported")
    lifecycle.after_implementation(db, row, result, success, actor=agent_id)
    db.commit()
    return task_json(row)

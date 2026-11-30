"""Task lifecycle: creation, claiming by IDE agents, progress and completion."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.exceptions import ConflictError, NotFoundError, ScopeViolation, ValidationFailed
from lib.schemas import TaskIn, TaskPatch
from services.serialize import task_json
from lib.timeutil import new_id
from models.run import Run
from models.work import Task
from rbac import accounts
from registry import service as registry
from models.project import Project
from services import agents, events, isolation, scope, settings_store
from workflow import retry as retry_policy

OPEN = ("backlog", "ready", "claimed", "running", "blocked", "in_review", "verifying")
BUSY = ("claimed", "running", "in_review", "verifying")
TERMINAL = ("done", "failed", "cancelled")


def get(db: Session, task_id: str) -> Task:
    row = db.get(Task, task_id)
    if row is None:
        raise NotFoundError(f"task {task_id} not found")
    return row


def list_tasks(db: Session, project_id: str | None = None, status: str | None = None,
               agent_id: str | None = None, mission_id: str | None = None, limit: int = 500, allowed: set[str] | None = None) -> list[dict]:
    query = select(Task).order_by(Task.priority, Task.created_at).limit(min(limit, 2000))
    query = accounts.restrict(query, Task.project_id, allowed)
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
    isolation.require_active_project(db, data.project_id)
    project = db.get(Project, data.project_id)
    isolation.check_task_references(db, data.project_id, mission_id=data.mission_id,
                                    parent_id=data.parent_id, depends_on=data.depends_on)
    row = Task(id=new_id("t"), project_id=data.project_id, mission_id=data.mission_id,
               parent_id=data.parent_id, title=data.title, description=data.description,
               acceptance=data.acceptance, component=scope.normalize(data.component),
               touches=_validate_paths(data.touches), depends_on=data.depends_on,
               priority=data.priority, status="ready", created_by=actor,
               max_attempts=retry_policy.attempt_limit(project.max_task_attempts if project else None,
                                                       int(settings_store.get(db, "max_task_attempts"))))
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
    """Delegates to the one evidence-gated registry transition."""
    registry.transition(db, task, status, actor, note)


def cancel(db: Session, task_id: str, actor: str = "operator") -> dict:
    from services import claims

    row = get(db, task_id)
    for run in db.scalars(select(Run).where(Run.task_id == row.id, Run.status.in_(agents.ACTIVE_RUN))):
        run.status, run.error = "cancelled", "task cancelled"
    claims.end_attempt(db, row, "cancelled", counted=False)
    claims.release(db, row.id)
    set_status(db, row, "cancelled", actor)
    db.commit()
    return task_json(row)


def retry(db: Session, task_id: str, actor: str = "operator") -> dict:
    row = get(db, task_id)
    if row.status not in ("failed", "blocked"):
        raise ConflictError(f"task is {row.status}; only failed or blocked tasks can be retried")
    row.attempts, row.review_verdict, row.not_before = 0, "", None
    row.assigned_agent_id = None
    set_status(db, row, "ready", actor, "retry requested")
    db.commit()
    return task_json(row)


def progress(db: Session, task_id: str, agent_id: str, note: str) -> dict:
    from services import claims

    row = get(db, task_id)
    if row.assigned_agent_id != agent_id:
        raise ScopeViolation("only the assigned agent can report progress")
    agents.touch(db, agent_id)
    claims.heartbeat(db, task_id, agent_id)
    events.record(db, "task.progress", f"{row.title}: {note[:300]}", actor=agent_id, project_id=row.project_id)
    db.commit()
    return task_json(row)


def complete(db: Session, task_id: str, agent_id: str, result: str, success: bool) -> dict:
    """An IDE agent reports the outcome of a claimed task."""
    from orchestrator import lifecycle

    row = get(db, task_id)
    if row.assigned_agent_id != agent_id or row.status != "running":
        raise ConflictError("task is not running under this agent")
    agents.touch(db, agent_id, "idle", "task reported")
    lifecycle.after_implementation(db, row, result, success, actor=agent_id)
    db.commit()
    return task_json(row)


def move(db: Session, task_id: str, target: str, actor: str, note: str = "") -> dict:
    """Operator move of a task, such as a board drag. Claims go through `claims.claim`, so a move
    into claimed or running is refused; leaving a claim frees its lease and gives the retry back."""
    from registry import transitions
    from services import claims

    row = db.get(Task, task_id, with_for_update=True)
    if row is None:
        raise NotFoundError(f"task {task_id} not found")
    if target in ("claimed", "running"):
        raise ConflictError(f"task cannot be moved to {target} directly; use the claim endpoint", field="status")
    if not transitions.is_legal(row.status, target):
        raise registry.IllegalTransition(row.status, target)
    if target == "cancelled":
        return cancel(db, task_id, actor)
    if row.status in claims.SETTLEABLE and target == "ready":
        claims.settle(db, row, True, actor)
    else:
        set_status(db, row, target, actor, note)
    db.commit()
    return task_json(row)
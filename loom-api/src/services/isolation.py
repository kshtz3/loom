"""Project isolation: defaults for per-project resources and cross-project reference checks."""
from sqlalchemy.orm import Session

from lib.exceptions import ConflictError, ValidationFailed
from models.project import Project
from models.work import Mission, Task

DEFAULT_BOARD = {"columns": ["backlog", "ready", "running", "in_review", "done"]}


def defaults_for(project_id: str) -> dict[str, str]:
    """Names that belong to one project only: worktree root, container network and knowledge partition."""
    return {
        "worktree_root": f"/workspaces/{project_id}",
        "network_name": f"loom-net-{project_id}",
        "knowledge_partition": f"project:{project_id}",
    }


def require_project(db: Session, project_id: str) -> Project:
    row = db.get(Project, project_id)
    if row is None:
        raise ValidationFailed(f"project {project_id} not found", field="project_id")
    return row


def require_active_project(db: Session, project_id: str) -> Project:
    row = require_project(db, project_id)
    if row.archived_at is not None:
        raise ConflictError(f"project {project_id} is archived", field="project_id")
    return row


def require_task_in(db: Session, project_id: str, task_id: str, field: str = "task_id") -> Task:
    row = db.get(Task, task_id)
    if row is None or row.project_id != project_id:
        raise ValidationFailed(f"task {task_id} is not a task of {project_id}", field=field)
    return row


def require_mission_in(db: Session, project_id: str, mission_id: str, field: str = "mission_id") -> Mission:
    row = db.get(Mission, mission_id)
    if row is None or row.project_id != project_id:
        raise ValidationFailed(f"mission {mission_id} is not a mission of {project_id}", field=field)
    return row


def check_task_references(db: Session, project_id: str, *, mission_id: str | None = None,
                          parent_id: str | None = None, depends_on: list[str] | None = None) -> None:
    """Reject a task insert that points at a mission or task of another project."""
    if mission_id:
        require_mission_in(db, project_id, mission_id)
    if parent_id:
        require_task_in(db, project_id, parent_id, "parent_id")
    for dep in depends_on or []:
        require_task_in(db, project_id, dep, "depends_on")


def check_message_references(db: Session, project_id: str | None, task_id: str | None) -> None:
    """Reject a message that names a task outside its own project."""
    if project_id:
        require_project(db, project_id)
    if task_id and project_id:
        require_task_in(db, project_id, task_id)

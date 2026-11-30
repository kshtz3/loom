"""Carry out an approved project deletion.

Order: cancel live runs, delete the project row (the database cascades to everything the project
owns), then release the files. Audit entries and events carry no foreign key to the project, so
they stay. Container and volume removal belongs to the container runtime, which is told which names
to remove through the `project.resources_released` event.
"""
import logging
import shutil
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from killswitch import state
from lib.exceptions import NotFoundError
from models.coordination import Approval, KillSwitchState
from models.project import Project
from models.run import Run
from services import audit, events

logger = logging.getLogger(__name__)

OPERATION = "delete_persistent_data"
KIND = "project"
AUDIT_DELETED = "project.deleted"
WORKSPACES_BASE = Path("/workspaces")


def target_for(project_id: str) -> str:
    return f"{KIND}:{project_id}"


def remove_worktrees(worktree_root: str, base: Path = WORKSPACES_BASE) -> str:
    """Delete a project's worktree directory when it sits strictly inside the workspaces base."""
    if not worktree_root:
        return "none"
    path = Path(worktree_root).resolve()
    root = base.resolve()
    if path == root or root not in path.parents:
        return "skipped_outside_workspaces"
    if not path.exists():
        return "absent"
    try:
        shutil.rmtree(path)
    except OSError:
        logger.exception("could not remove worktrees at %s", path)
        return "failed"
    return "removed"


def _cancel_live_runs(db: Session, project_id: str, actor: str) -> int:
    from services import runs  # deferred: services.runs imports services.projects, which imports this package

    ids = list(db.scalars(select(Run.id).where(Run.project_id == project_id, Run.status.in_(state.LIVE_RUNS))))
    for run_id in ids:
        runs.cancel(db, run_id, actor=actor, requeue=False)
    return len(ids)


def _forget_kill_switch(db: Session, project_id: str) -> None:
    db.execute(delete(KillSwitchState).where(KillSwitchState.scope == "project",
                                             KillSwitchState.scope_id == project_id))
    state.mirror("project", project_id, False, "stop")


def remove_project(db: Session, project_id: str, actor: str, approval_id: str = "") -> dict[str, Any]:
    """Delete one project and release its resources. The audit trail is kept."""
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"project {project_id} not found")
    names = {"worktree_root": project.worktree_root, "network_name": project.network_name,
             "knowledge_partition": project.knowledge_partition}
    cancelled = _cancel_live_runs(db, project_id, actor)
    _forget_kill_switch(db, project_id)
    db.delete(project)
    events.record(db, "project.deleted", f"Project {project.name} deleted", actor=actor, project_id=project_id,
                  data={"approval_id": approval_id, "runs_cancelled": cancelled})
    db.commit()
    audit.record(AUDIT_DELETED, actor_user_id=actor, project_id=project_id,
                 target=f"{approval_id}:{project_id}" if approval_id else project_id)
    worktrees = remove_worktrees(names["worktree_root"])
    events.record(db, "project.resources_released", f"Resources of project {project_id} released",
                  actor=actor, project_id=project_id, data={**names, "worktrees": worktrees})
    db.commit()
    return {"deleted": project_id, "runs_cancelled": cancelled, "worktrees": worktrees,
            "container_network": names["network_name"]}


def execute(db: Session, approval: Approval) -> dict[str, Any]:
    """Executor registered for a granted project deletion."""
    project_id = approval.target.partition(":")[2]
    return remove_project(db, project_id, approval.decided_by or "system", approval.id)

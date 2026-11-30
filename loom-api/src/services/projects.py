"""Project registration, scope and autonomy."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.exceptions import ConflictError, NotFoundError, ValidationFailed
from lib.timeutil import utcnow
from lib.schemas import ProjectIn, ProjectPatch
from services.serialize import project_json
from models.agent import Agent
from models.project import Project, ProjectAgent
from approvals import project_delete, risk
from approvals import service as approvals
from services import events, isolation


def agent_ids(db: Session, project_id: str) -> list[str]:
    rows = db.scalars(select(ProjectAgent.agent_id).where(ProjectAgent.project_id == project_id))
    return sorted(rows)


def get(db: Session, project_id: str) -> Project:
    row = db.get(Project, project_id)
    if row is None:
        raise NotFoundError(f"project {project_id} not found")
    return row


def view(db: Session, row: Project) -> dict:
    return project_json(row, agent_ids(db, row.id))


def list_all(db: Session, allowed: set[str] | None = None, include_archived: bool = False) -> list[dict]:
    """Projects ordered by name. `allowed` limits the list to those ids; None means all."""
    query = select(Project).order_by(Project.name)
    if allowed is not None:
        query = query.where(Project.id.in_(allowed))
    if not include_archived:
        query = query.where(Project.archived_at.is_(None))
    return [view(db, p) for p in db.scalars(query)]


def is_authorized(db: Session, project_id: str, agent_id: str) -> bool:
    return db.get(ProjectAgent, (project_id, agent_id)) is not None


def _set_agents(db: Session, project_id: str, ids: list[str]) -> None:
    for agent_id in ids:
        if db.get(Agent, agent_id) is None:
            raise ValidationFailed(f"agent {agent_id} not registered")
    db.query(ProjectAgent).filter(ProjectAgent.project_id == project_id).delete()
    for agent_id in sorted(set(ids)):
        db.add(ProjectAgent(project_id=project_id, agent_id=agent_id))


def create(db: Session, data: ProjectIn, actor: str = "operator") -> dict:
    if db.get(Project, data.id):
        raise ConflictError(f"project {data.id} already exists")
    names = isolation.defaults_for(data.id)
    if data.worktree_root:
        names["worktree_root"] = data.worktree_root
    row = Project(id=data.id, name=data.name, root_path=data.root_path,
                  mount_path=data.mount_path, description=data.description,
                  quality_rules=data.quality_rules, context_files=data.context_files,
                  env_vars=data.env_vars, board=data.board or isolation.DEFAULT_BOARD,
                  budget_cents=data.budget_cents, **names)
    db.add(row)
    db.flush()
    _set_agents(db, row.id, data.agent_ids)
    events.record(db, "project.created", f"Project {row.name} registered", actor=actor, project_id=row.id)
    db.commit()
    return view(db, row)


def update(db: Session, project_id: str, patch: ProjectPatch, actor: str = "operator") -> dict:
    row = get(db, project_id)
    if row.archived_at is not None:
        raise ConflictError(f"project {project_id} is archived")
    changes = patch.model_dump(exclude_none=True)
    for key, value in changes.items():
        setattr(row, key, value)
    if "autonomous" in changes:
        state = "ON" if row.autonomous else "OFF"
        events.record(db, "project.autonomy", f"{row.name}: autonomous mode {state}",
                      actor=actor, project_id=row.id, data={"autonomous": row.autonomous})
    if "status" in changes:
        events.record(db, "project.status", f"{row.name}: {row.status}", actor=actor, project_id=row.id)
    if set(changes) - {"autonomous", "status"}:
        events.record(db, "project.updated", f"{row.name} updated", actor=actor, project_id=row.id)
    db.commit()
    return view(db, row)


def set_agents(db: Session, project_id: str, ids: list[str], actor: str = "operator") -> dict:
    row = get(db, project_id)
    _set_agents(db, project_id, ids)
    events.record(db, "project.agents", f"{row.name}: authorized agents set", actor=actor,
                  project_id=project_id, data={"agent_ids": sorted(set(ids))})
    db.commit()
    return view(db, row)


def archive(db: Session, project_id: str, actor: str = "operator") -> dict:
    """Archive a project: it leaves the default list and stops accepting new work. Idempotent."""
    row = get(db, project_id)
    if row.archived_at is None:
        row.archived_at = utcnow()
        row.status = "archived"
        row.autonomous = False
        events.record(db, "project.archived", f"Project {row.name} archived", actor=actor, project_id=row.id)
        db.commit()
    return view(db, row)


def delete(db: Session, project_id: str, actor: str = "operator") -> dict:
    """Delete a project. A High-risk deletion waits for an operator Approval (BR-APPR-001)."""
    row = get(db, project_id)
    if not risk.is_high(db, project_delete.OPERATION):
        return {"status": "deleted", **project_delete.remove_project(db, project_id, actor)}
    approval = approvals.request(db, project_id=project_id, operation=project_delete.OPERATION,
                                 requested_by=actor, target=project_delete.target_for(project_id),
                                 reason=f"delete project {row.name}")
    return {"status": "pending_approval", "approval": approvals.approval_json(approval)}
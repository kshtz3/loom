"""Project registration, scope and autonomy."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from conductor.lib.exceptions import ConflictError, NotFoundError, ValidationFailed
from conductor.lib.schemas import ProjectIn, ProjectPatch
from conductor.lib.serialize import project_json
from conductor.models import Agent, Project, ProjectAgent
from conductor.services import events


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


def list_all(db: Session) -> list[dict]:
    return [view(db, p) for p in db.scalars(select(Project).order_by(Project.name))]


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
    row = Project(id=data.id, name=data.name, root_path=data.root_path,
                  mount_path=data.mount_path, description=data.description,
                  quality_rules=data.quality_rules, context_files=data.context_files)
    db.add(row)
    db.flush()
    _set_agents(db, row.id, data.agent_ids)
    events.record(db, "project.created", f"Project {row.name} registered", actor=actor, project_id=row.id)
    db.commit()
    return view(db, row)


def update(db: Session, project_id: str, patch: ProjectPatch, actor: str = "operator") -> dict:
    row = get(db, project_id)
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


def delete(db: Session, project_id: str, actor: str = "operator") -> None:
    row = get(db, project_id)
    db.delete(row)
    events.record(db, "project.deleted", f"Project {row.name} deleted", actor=actor)
    db.commit()

"""Projects and workspaces."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from conductor.lib.db import get_db
from conductor.lib.schemas import ProjectIn, ProjectPatch
from conductor.orchestrator import context
from conductor.services import projects

router = APIRouter(prefix="/api/projects", tags=["projects"])


class AgentIds(BaseModel):
    agent_ids: list[str]


@router.get("")
def list_projects(db: Session = Depends(get_db)) -> list[dict]:
    return projects.list_all(db)


@router.post("")
def create_project(body: ProjectIn, db: Session = Depends(get_db)) -> dict:
    return projects.create(db, body)


@router.get("/{project_id}")
def get_project(project_id: str, db: Session = Depends(get_db)) -> dict:
    return projects.view(db, projects.get(db, project_id))


@router.patch("/{project_id}")
def update_project(project_id: str, body: ProjectPatch, db: Session = Depends(get_db)) -> dict:
    return projects.update(db, project_id, body)


@router.put("/{project_id}/agents")
def set_agents(project_id: str, body: AgentIds, db: Session = Depends(get_db)) -> dict:
    return projects.set_agents(db, project_id, body.agent_ids)


@router.delete("/{project_id}")
def delete_project(project_id: str, db: Session = Depends(get_db)) -> dict:
    projects.delete(db, project_id)
    return {"deleted": project_id}


@router.get("/{project_id}/context")
def project_context(project_id: str, db: Session = Depends(get_db)) -> dict:
    return context.build(projects.get(db, project_id))

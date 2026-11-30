"""Projects and workspaces. Access is enforced centrally by the rbac middleware."""
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.schemas import ProjectIn, ProjectPatch
from orchestrator import context
from rbac import accounts
from services import projects
from workspace import vscode_workspace

router = APIRouter(prefix="/api/projects", tags=["projects"])


class AgentIds(BaseModel):
    agent_ids: list[str]


class WorkspaceFolderIn(BaseModel):
    path: str
    name: str | None = None


class WorkspaceImportIn(BaseModel):
    workspace_path: str | None = None
    folders: list[WorkspaceFolderIn] | None = None


def _actor(request: Request) -> str:
    return getattr(request.state, "user_id", None) or "operator"


@router.get("", summary="List the projects the caller belongs to")
def list_projects(request: Request, include_archived: bool = False, db: Session = Depends(get_db)) -> list[dict]:
    allowed = accounts.visible_project_ids(db, request.state.principal)
    return projects.list_all(db, allowed, include_archived)


@router.post("", status_code=201, summary="Create a project with its own isolated resources")
def create_project(body: ProjectIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return projects.create(db, body, _actor(request))


@router.post("/import-workspace", summary="Import projects from a VS Code / Antigravity .code-workspace file")
def import_workspace(body: WorkspaceImportIn, request: Request, db: Session = Depends(get_db)) -> dict:
    from pathlib import Path, PurePosixPath
    if body.workspace_path:
        folders = vscode_workspace.resolve_workspace_folders(Path(body.workspace_path))
    else:
        folders = [
            {
                "id": vscode_workspace._slugify(f.name or Path(f.path).name),
                "name": f.name or Path(f.path).name,
                "host_path": f.path,
                "container_path": str(PurePosixPath("/projects") / vscode_workspace._slugify(f.name or Path(f.path).name)),
            }
            for f in (body.folders or [])
        ]
    return vscode_workspace.import_workspace_folders(db, folders, actor=_actor(request))


@router.get("/{project_id}", summary="Read one project")
def get_project(project_id: str, db: Session = Depends(get_db)) -> dict:
    return projects.view(db, projects.get(db, project_id))


@router.patch("/{project_id}", summary="Update a project")
def update_project(project_id: str, body: ProjectPatch, request: Request,
                   db: Session = Depends(get_db)) -> dict:
    return projects.update(db, project_id, body, _actor(request))


@router.post("/{project_id}/archive", summary="Archive a project")
def archive_project(project_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    return projects.archive(db, project_id, _actor(request))


@router.put("/{project_id}/agents", summary="Set the agents authorized for a project")
def set_agents(project_id: str, body: AgentIds, request: Request, db: Session = Depends(get_db)) -> dict:
    return projects.set_agents(db, project_id, body.agent_ids, _actor(request))


@router.delete("/{project_id}", summary="Delete a project once a High-risk approval is granted")
def delete_project(project_id: str, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    """Answers 202 with the pending approval until an operator grants it; the grant deletes the project."""
    result = projects.delete(db, project_id, _actor(request))
    if result["status"] == "pending_approval":
        response.status_code = 202
    return result


@router.get("/{project_id}/context", summary="Build the agent context of a project")
def project_context(project_id: str, db: Session = Depends(get_db)) -> dict:
    return context.build(projects.get(db, project_id))

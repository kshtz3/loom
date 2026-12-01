"""Projects and workspaces. Access is enforced centrally by the rbac middleware."""
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.exceptions import ValidationFailed
from lib.schemas import ProjectIn, ProjectPatch
from orchestrator import context, loop_engine
from rbac import accounts
from services import projects
from workspace import vscode_workspace

router = APIRouter(prefix="/api/projects", tags=["projects"])


class AgentIds(BaseModel):
    agent_ids: list[str]


class AutonomyModeBody(BaseModel):
    autonomy_mode: str


class WorkspaceFolderIn(BaseModel):
    path: str
    name: str | None = None


class WorkspaceImportIn(BaseModel):
    workspace_path: str | None = None
    folders: list[WorkspaceFolderIn] | None = None


class WorkspaceSyncIn(BaseModel):
    workspace_path: str | None = None
    workspace_json: str | None = None
    folders: list[WorkspaceFolderIn] | None = None
    apply: bool = True
    archive_removed: bool = False


class WorkspaceSyncOut(BaseModel):
    added: list[dict[str, Any]]
    removed: list[dict[str, Any]]
    unchanged: list[str]
    created: list[str]
    archived: list[str]
    applied: bool
    total_folders: int
    compose_override: str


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


@router.post(
    "/sync-workspace",
    summary="Compute and optionally apply a .code-workspace folder sync plan",
    response_model=WorkspaceSyncOut,
)
def sync_workspace(body: WorkspaceSyncIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.workspace_path:
        folders = vscode_workspace.resolve_workspace_folders(Path(body.workspace_path))
    elif body.workspace_json:
        parsed = vscode_workspace.parse_workspace_json(body.workspace_json)
        folders = vscode_workspace.resolve_folder_entries(parsed["folders"])
    elif body.folders is not None:
        raw = [{"path": f.path, "name": f.name} for f in body.folders]
        folders = vscode_workspace.resolve_folder_entries(raw)
    else:
        raise ValidationFailed("workspace_path, workspace_json, or folders is required", field="workspace_path")
    return vscode_workspace.sync_workspace_folders(
        db,
        folders,
        apply=body.apply,
        archive_removed=body.archive_removed,
        actor=_actor(request),
    )


@router.get("/{project_id}", summary="Read one project")
def get_project(project_id: str, db: Session = Depends(get_db)) -> dict:
    return projects.view(db, projects.get(db, project_id))


@router.patch("/{project_id}", summary="Update a project")
def update_project(project_id: str, body: ProjectPatch, request: Request,
                   db: Session = Depends(get_db)) -> dict:
    return projects.update(db, project_id, body, _actor(request))


@router.patch("/{project_id}/autonomy-mode", summary="Set the autonomy mode of a project")
def set_autonomy_mode(project_id: str, body: AutonomyModeBody, request: Request,
                      db: Session = Depends(get_db)) -> dict:
    return loop_engine.set_autonomy_mode(db, project_id, body.autonomy_mode, actor=_actor(request))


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

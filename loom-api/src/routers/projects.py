"""Projects and workspaces. Access is enforced centrally by the rbac middleware."""
import json
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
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
    workspace_json: dict[str, Any] | None = None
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


class WorkspaceCandidateOut(BaseModel):
    name: str
    path: str
    kind: Literal["code-workspace", "directory"]
    folders_count: int


class BrowseWorkspacesOut(BaseModel):
    workspaces: list[WorkspaceCandidateOut]


class OpenLocalProjectIn(BaseModel):
    """Request body to open or register a local workspace directory."""

    path: str = Field(min_length=1, max_length=500)
    name: str | None = Field(default=None, max_length=160)


class OpenLocalProjectOut(BaseModel):
    """Project record and live readiness returned after opening a local workspace."""

    project: dict[str, Any]
    readiness: dict[str, Any]
    created: bool


class ProjectReadinessOut(BaseModel):
    """Checklist of project workspace, credential pool, sandbox agent, and autonomy readiness."""

    project_id: str
    ready: bool
    workspace_ready: bool
    git_ready: bool
    pool_ready: bool
    pool_credentials: int
    sandbox_ready: bool
    sandbox_agents: int
    autonomy_ready: bool
    autonomy_mode: str
    kill_switch_open: bool
    missing: list[str]


def _actor(request: Request) -> str:
    return getattr(request.state, "user_id", None) or "operator"


@router.get("", summary="List the projects the caller belongs to")
def list_projects(request: Request, include_archived: bool = False, db: Session = Depends(get_db)) -> list[dict]:
    allowed = accounts.visible_project_ids(db, request.state.principal)
    return projects.list_all(db, allowed, include_archived)


@router.post("", status_code=201, summary="Create a project with its own isolated resources")
def create_project(body: ProjectIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return projects.create(db, body, _actor(request))


_IGNORED_SCAN_DIRS = frozenset({
    "__pycache__",
    "node_modules",
    "venv",
    "dist",
    "build",
    "target",
})
_PROJECT_MARKERS = (
    ".git",
    "pyproject.toml",
    "package.json",
    "Cargo.toml",
    "go.mod",
    "pom.xml",
    "build.gradle",
    "Makefile",
    "README.md",
)


def _safe_workspace_roots() -> list[tuple[Path, bool]]:
    """Return existing deduplicated workspace scan roots with a dedicated-root flag."""
    roots: list[tuple[Path, bool]] = []
    seen: set[Path] = set()
    candidates = [
        (Path("/projects"), True),
        (Path("/workspaces"), True),
        (Path.cwd(), False),
    ]
    for candidate, dedicated in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.is_dir() and resolved not in seen:
            seen.add(resolved)
            roots.append((resolved, dedicated))
    return roots


def _count_workspace_folders(ws_file: Path) -> int:
    """Count folder entries inside a .code-workspace file, returning 0 if malformed."""
    try:
        parsed = vscode_workspace.parse_workspace_json(ws_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, ValidationFailed):
        return 0
    return len(parsed["folders"])


def _is_scannable_subdir(path: Path) -> bool:
    return path.is_dir() and not path.name.startswith(".") and path.name not in _IGNORED_SCAN_DIRS


def _is_project_subdir(path: Path, dedicated_root: bool) -> bool:
    if not _is_scannable_subdir(path):
        return False
    if dedicated_root:
        return True
    return any((path / marker).exists() for marker in _PROJECT_MARKERS)


def _collect_code_workspaces(
    root: Path,
    children: list[Path],
    seen_paths: set[Path],
) -> list[dict[str, Any]]:
    """Collect *.code-workspace files up to depth 2 under a root directory."""
    ws_candidates = list(root.glob("*.code-workspace"))
    for child in children:
        if _is_scannable_subdir(child):
            ws_candidates.extend(child.glob("*.code-workspace"))
    items: list[dict[str, Any]] = []
    for ws_file in sorted(ws_candidates, key=lambda p: str(p)):
        resolved_ws = ws_file.resolve()
        if resolved_ws in seen_paths or not resolved_ws.is_file():
            continue
        seen_paths.add(resolved_ws)
        items.append({
            "name": ws_file.stem,
            "path": str(resolved_ws),
            "kind": "code-workspace",
            "folders_count": _count_workspace_folders(resolved_ws),
        })
    return items


def _collect_project_dirs(
    children: list[Path],
    dedicated_root: bool,
    seen_paths: set[Path],
) -> list[dict[str, Any]]:
    """Collect top-level git/project subdirectories under a root directory."""
    items: list[dict[str, Any]] = []
    for child in children:
        if not _is_project_subdir(child, dedicated_root):
            continue
        resolved_dir = child.resolve()
        if resolved_dir in seen_paths:
            continue
        seen_paths.add(resolved_dir)
        items.append({
            "name": child.name,
            "path": str(resolved_dir),
            "kind": "directory",
            "folders_count": 1,
        })
    return items


@router.post("/import-workspace", summary="Import projects from a VS Code / Antigravity .code-workspace file")
def import_workspace(body: WorkspaceImportIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.workspace_path:
        folders = vscode_workspace.resolve_workspace_folders(Path(body.workspace_path))
    elif body.workspace_json is not None:
        parsed = vscode_workspace.parse_workspace_json(json.dumps(body.workspace_json))
        folders = vscode_workspace.resolve_folder_entries(parsed["folders"])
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


@router.get(
    "/browse-workspaces",
    summary="Discover local .code-workspace files and project directories",
    response_model=BrowseWorkspacesOut,
)
def browse_workspaces() -> dict[str, list[dict[str, Any]]]:
    """Scan safe workspace roots for .code-workspace files (depth <= 2) and project subdirectories."""
    workspaces: list[dict[str, Any]] = []
    seen_paths: set[Path] = set()
    for root, dedicated in _safe_workspace_roots():
        try:
            children = sorted(root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            children = []
        workspaces.extend(_collect_code_workspaces(root, children, seen_paths))
        workspaces.extend(_collect_project_dirs(children, dedicated, seen_paths))
    workspaces.sort(key=lambda item: (0 if item["kind"] == "code-workspace" else 1, item["name"].lower(), item["path"]))
    return {"workspaces": workspaces}


@router.post(
    "/open-local",
    response_model=OpenLocalProjectOut,
    summary="Open or register a local workspace directory as a project",
)
def open_local_project(
    body: OpenLocalProjectIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Match an existing project by normalized root_path or create one with a unique slug id."""
    return projects.open_local(db, body.path, name=body.name, actor=_actor(request))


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


@router.get(
    "/{project_id}/readiness",
    response_model=ProjectReadinessOut,
    summary="Report workspace clone, credential pool, sandbox agent, and autonomy readiness",
)
def project_readiness(project_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return a structured readiness checklist for dispatching autonomous sandbox work."""
    return projects.readiness(db, project_id)

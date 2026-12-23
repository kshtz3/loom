"""IDE workbench sessions, workspace tabs, quality findings, and test discovery/runner routes."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.exceptions import NotFoundError
from models.project import Project
from rbac.sessions import Principal
from services import ide_workspace, quality_findings, test_runs, worktree_files

router = APIRouter(tags=["ide"])
_project_ide_router = APIRouter(prefix="/api/projects/{project_id}", tags=["ide"])
_sessions_router = APIRouter(prefix="/api/ide", tags=["ide"])

Severity = Literal["blocker", "critical", "major", "minor", "info"]
Tool = Literal["lint", "type_check", "sonar_scan"]


class FindingIn(BaseModel):
    file: str = Field(min_length=1, max_length=500)
    line: int = Field(default=0, ge=0)
    severity: Severity
    rule: str = Field(default="", max_length=120)
    message: str = Field(default="", max_length=500)


class FindingsIn(BaseModel):
    tool: Tool
    findings: list[FindingIn] = Field(max_length=quality_findings.MAX_FINDINGS)
    task_id: str | None = Field(default=None, max_length=32)


class DiscoverIn(BaseModel):
    path: str = Field(default=".", max_length=1024)
    task_id: str | None = Field(default=None, max_length=32)


class RunTestsIn(BaseModel):
    container_id: str = Field(min_length=1, max_length=128)
    framework: Literal["pytest", "vitest"] = "pytest"
    target: str = Field(default=".", max_length=1024)
    task_id: str | None = Field(default=None, max_length=32)


class IdeSessionCreateIn(BaseModel):
    """Request body for creating a persistent IDE workbench session."""

    project_id: str = Field(min_length=1, max_length=64)
    worktree_id: str | None = Field(default=None, max_length=32)
    mission_id: str | None = Field(default=None, max_length=32)
    client_kind: Literal["desktop", "browser", "web"] = "desktop"
    host_os: str = Field(default="", max_length=32)
    workspace_root: str = Field(default="", max_length=500)
    active_view: str = Field(default="workbench", max_length=64)
    active_tab_id: str | None = Field(default=None, max_length=64)
    layout_json: dict[str, Any] = Field(default_factory=dict)


class IdeSessionPatchIn(BaseModel):
    """Partial update payload for an existing IDE session."""

    worktree_id: str | None = Field(default=None, max_length=32)
    mission_id: str | None = Field(default=None, max_length=32)
    host_os: str | None = Field(default=None, max_length=32)
    workspace_root: str | None = Field(default=None, max_length=500)
    active_view: str | None = Field(default=None, max_length=64)
    active_tab_id: str | None = Field(default=None, max_length=64)
    layout_json: dict[str, Any] | None = None
    status: Literal["active", "disconnected", "closed"] | None = None


class IdeSessionOut(BaseModel):
    """Serialized IDE session response."""

    id: str
    project_id: str
    user_id: str | None = None
    worktree_id: str | None = None
    mission_id: str | None = None
    client_kind: str
    host_os: str
    workspace_root: str
    active_view: str
    active_tab_id: str | None = None
    layout_json: dict[str, Any]
    status: str
    last_seen_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    closed_at: str | None = None


class WorkspaceTabIn(BaseModel):
    """One tab entry inside PUT /api/ide/sessions/{session_id}/tabs."""

    id: str | None = Field(default=None, max_length=64)
    worktree_id: str | None = Field(default=None, max_length=32)
    tab_kind: Literal["editor", "diff", "terminal", "view", "wiki", "ledger", "topology"] = "editor"
    title: str = Field(default="", max_length=240)
    file_path: str = Field(default="", max_length=500)
    view_id: str = Field(default="", max_length=64)
    position: int | None = Field(default=None, ge=0)
    pinned: bool = False
    dirty: bool = False
    state_json: dict[str, Any] = Field(default_factory=dict)


class WorkspaceTabsPutIn(BaseModel):
    """Request body replacing the tab list of an IDE session."""

    tabs: list[WorkspaceTabIn] = Field(default_factory=list, max_length=ide_workspace.MAX_TABS_PER_SESSION)
    active_tab_id: str | None = Field(default=None, max_length=64)


class WorkspaceTabOut(BaseModel):
    """Serialized WorkspaceTab item."""

    id: str
    ide_session_id: str
    project_id: str
    worktree_id: str | None = None
    tab_kind: str
    title: str
    file_path: str
    view_id: str
    position: int
    pinned: bool
    dirty: bool
    state_json: dict[str, Any]
    created_at: str | None = None
    updated_at: str | None = None


class WorkspaceTabsOut(BaseModel):
    """Response payload for GET/PUT /api/ide/sessions/{session_id}/tabs."""

    ide_session_id: str
    project_id: str
    active_tab_id: str | None = None
    tabs: list[WorkspaceTabOut]


def _actor(request: Request) -> str:
    return request.state.principal.user_id


def _principal(request: Request) -> Principal | None:
    return getattr(request.state, "principal", None)


def _require_project(db: Session, project_id: str) -> None:
    if db.get(Project, project_id) is None:
        raise NotFoundError(f"project {project_id} not found")


@_project_ide_router.get(
    "/quality/findings",
    response_model=dict,
    summary="Lint, type check and Sonar findings of a project grouped by file and severity",
)
def get_findings(project_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    _require_project(db, project_id)
    return quality_findings.findings(db, project_id)


@_project_ide_router.post(
    "/quality/findings",
    response_model=dict,
    status_code=201,
    summary="Record the findings of one lint, type check or Sonar run",
)
def post_findings(
    project_id: str, body: FindingsIn, request: Request, db: Session = Depends(get_db)
) -> dict[str, Any]:
    _require_project(db, project_id)
    items = [item.model_dump() for item in body.findings]
    return quality_findings.record(db, project_id, body.tool, items, _actor(request), body.task_id)


@_project_ide_router.post(
    "/tests/discover",
    response_model=dict,
    summary="Discover test files in a project worktree",
)
def discover_tests(project_id: str, body: DiscoverIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    return worktree_files.discover_tests(db, project_id, body.path, body.task_id)


@_project_ide_router.post(
    "/tests/run",
    response_model=dict,
    status_code=201,
    summary="Run tests in a container of the project and record the result",
)
def run_tests(
    project_id: str, body: RunTestsIn, request: Request, db: Session = Depends(get_db)
) -> dict[str, Any]:
    _require_project(db, project_id)
    return test_runs.run(
        db, project_id, body.container_id, body.framework, body.target, _actor(request), body.task_id
    )


@_project_ide_router.get(
    "/tests/results",
    response_model=list[dict],
    summary="Recorded test runs of a project, newest first, or one run by id",
)
def test_results(
    project_id: str,
    run_id: str | None = None,
    limit: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    _require_project(db, project_id)
    return test_runs.results(db, project_id, run_id, limit)


@_sessions_router.get(
    "/sessions",
    response_model=list[IdeSessionOut],
    summary="List IDE workbench sessions visible to the caller",
)
def list_ide_sessions(
    request: Request,
    project_id: str | None = None,
    include_closed: bool = False,
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List persistent desktop/browser IDE sessions."""
    return ide_workspace.list_sessions(
        db,
        project_id=project_id,
        principal=_principal(request),
        include_closed=include_closed,
    )


@_sessions_router.post(
    "/sessions",
    status_code=201,
    response_model=IdeSessionOut,
    summary="Create a persistent IDE workbench session",
)
def create_ide_session(
    body: IdeSessionCreateIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create and persist an IDE workbench session for a project."""
    return ide_workspace.create_session(
        db,
        project_id=body.project_id,
        principal=_principal(request),
        worktree_id=body.worktree_id,
        mission_id=body.mission_id,
        client_kind=body.client_kind,
        host_os=body.host_os,
        workspace_root=body.workspace_root,
        active_view=body.active_view,
        active_tab_id=body.active_tab_id,
        layout_json=body.layout_json,
    )


@_sessions_router.patch(
    "/sessions/{session_id}",
    response_model=IdeSessionOut,
    summary="Update layout, active view, worktree, or status of an IDE session",
)
def patch_ide_session(
    session_id: str,
    body: IdeSessionPatchIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Partially update an existing IDE session."""
    return ide_workspace.patch_session(
        db,
        session_id,
        principal=_principal(request),
        updates=body.model_dump(exclude_unset=True),
    )


@_sessions_router.get(
    "/sessions/{session_id}/tabs",
    response_model=WorkspaceTabsOut,
    summary="Get open workspace tabs for an IDE session",
)
def get_ide_session_tabs(
    session_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List persisted tabs inside an IDE session."""
    return ide_workspace.get_tabs(db, session_id, principal=_principal(request))


@_sessions_router.put(
    "/sessions/{session_id}/tabs",
    response_model=WorkspaceTabsOut,
    summary="Replace persisted workspace tabs for an IDE session",
)
def put_ide_session_tabs(
    session_id: str,
    body: WorkspaceTabsPutIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Save the ordered list of workspace tabs for an IDE session."""
    return ide_workspace.put_tabs(
        db,
        session_id,
        [tab.model_dump() for tab in body.tabs],
        active_tab_id=body.active_tab_id,
        principal=_principal(request),
    )


router.include_router(_project_ide_router)
router.include_router(_sessions_router)

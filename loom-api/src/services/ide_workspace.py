"""Persistent IDE workspace session and editor tab management."""
from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from lib.exceptions import AuthorizationError, NotFoundError, ValidationFailed
from lib.timeutil import iso, new_id, utcnow
from models.ide import IDE_SESSION_STATUSES, IdeSession, WorkspaceTab
from models.identity import User
from models.project import Project
from models.work import Mission
from models.worktree import Worktree
from rbac import accounts
from rbac.policy import PRIVILEGED_ROLES, is_allowed
from rbac.sessions import Principal

VALID_CLIENT_KINDS = frozenset({"desktop", "browser", "web"})
VALID_TAB_KINDS = frozenset({"editor", "diff", "terminal", "view", "wiki", "ledger", "topology"})
MAX_TABS_PER_SESSION = 100


def _require_project(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"project {project_id} not found", field="project_id")
    return project


def _require_session_access(
    db: Session,
    session_id: str,
    principal: Principal | None,
    *,
    write: bool = False,
) -> IdeSession:
    row = db.get(IdeSession, session_id)
    if row is None:
        raise NotFoundError(f"IDE session {session_id} not found", field="session_id")
    if principal is None or principal.service or principal.role in PRIVILEGED_ROLES:
        return row
    member_role = accounts.membership_role(db, principal.user_id, row.project_id)
    required = "maintainer" if write else "viewer"
    if not is_allowed(principal.role, member_role, row.project_id, required):
        raise AuthorizationError(f"role {required} is required for project {row.project_id}")
    return row


def _validate_project_refs(
    db: Session,
    project_id: str,
    *,
    worktree_id: str | None = None,
    mission_id: str | None = None,
) -> None:
    if worktree_id is not None:
        wt = db.get(Worktree, worktree_id)
        if wt is None or wt.project_id != project_id:
            raise ValidationFailed(
                f"worktree {worktree_id} is not a worktree of {project_id}",
                field="worktree_id",
            )
    if mission_id is not None:
        mission = db.get(Mission, mission_id)
        if mission is None or mission.project_id != project_id:
            raise ValidationFailed(
                f"mission {mission_id} is not a mission of {project_id}",
                field="mission_id",
            )


def _clean_tab_path(raw: str) -> str:
    cleaned = raw.replace("\\", "/").strip()
    if not cleaned:
        return ""
    if "\x00" in cleaned or ".." in [part for part in cleaned.split("/") if part]:
        raise ValidationFailed("tab file_path must not contain '..' or null bytes", field="file_path")
    return cleaned[:500]


def session_json(row: IdeSession) -> dict[str, Any]:
    """Serialize an IdeSession ORM instance into an API response dictionary."""
    return {
        "id": row.id,
        "project_id": row.project_id,
        "user_id": row.user_id,
        "worktree_id": row.worktree_id,
        "mission_id": row.mission_id,
        "client_kind": row.client_kind,
        "host_os": row.host_os,
        "workspace_root": row.workspace_root,
        "active_view": row.active_view,
        "active_tab_id": row.active_tab_id,
        "layout_json": row.layout_json or {},
        "status": row.status,
        "last_seen_at": iso(row.last_seen_at),
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
        "closed_at": iso(row.closed_at),
    }


def tab_json(row: WorkspaceTab) -> dict[str, Any]:
    """Serialize a WorkspaceTab ORM instance into an API response dictionary."""
    return {
        "id": row.id,
        "ide_session_id": row.ide_session_id,
        "project_id": row.project_id,
        "worktree_id": row.worktree_id,
        "tab_kind": row.tab_kind,
        "title": row.title,
        "file_path": row.file_path,
        "view_id": row.view_id,
        "position": row.position,
        "pinned": bool(row.pinned),
        "dirty": bool(row.dirty),
        "state_json": row.state_json or {},
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }


def list_sessions(
    db: Session,
    *,
    project_id: str | None = None,
    principal: Principal | None = None,
    include_closed: bool = False,
) -> list[dict[str, Any]]:
    """List IDE sessions visible to the caller, optionally filtered by project."""
    stmt = select(IdeSession).order_by(IdeSession.last_seen_at.desc(), IdeSession.created_at.desc())
    if principal is not None:
        allowed = accounts.visible_project_ids(db, principal)
        if project_id is not None and allowed is not None and project_id not in allowed:
            raise AuthorizationError(f"role viewer is required for project {project_id}")
        stmt = accounts.restrict(stmt, IdeSession.project_id, allowed)
    if project_id is not None:
        stmt = stmt.where(IdeSession.project_id == project_id)
    if not include_closed:
        stmt = stmt.where(IdeSession.status != "closed")
    return [session_json(row) for row in db.scalars(stmt)]


def create_session(
    db: Session,
    *,
    project_id: str,
    principal: Principal | None = None,
    worktree_id: str | None = None,
    mission_id: str | None = None,
    client_kind: str = "desktop",
    host_os: str = "",
    workspace_root: str = "",
    active_view: str = "workbench",
    active_tab_id: str | None = None,
    layout_json: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a persistent IDE workbench session scoped to a project."""
    _require_project(db, project_id)
    _validate_project_refs(db, project_id, worktree_id=worktree_id, mission_id=mission_id)
    kind = (client_kind or "desktop").strip().lower()
    if kind not in VALID_CLIENT_KINDS:
        raise ValidationFailed(
            f"client_kind must be one of: {', '.join(sorted(VALID_CLIENT_KINDS))}",
            field="client_kind",
        )
    user_id: str | None = None
    if principal is not None and not principal.service and db.get(User, principal.user_id) is not None:
        user_id = principal.user_id
    now = utcnow()
    row = IdeSession(
        id=new_id("ide"),
        project_id=project_id,
        user_id=user_id,
        worktree_id=worktree_id,
        mission_id=mission_id,
        client_kind=kind,
        host_os=(host_os or "").strip()[:32],
        workspace_root=(workspace_root or "").strip()[:500],
        active_view=(active_view or "workbench").strip()[:64] or "workbench",
        active_tab_id=active_tab_id,
        layout_json=dict(layout_json or {}),
        status="active",
        last_seen_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return session_json(row)


def patch_session(
    db: Session,
    session_id: str,
    *,
    principal: Principal | None = None,
    updates: dict[str, Any],
) -> dict[str, Any]:
    """Update layout, active view, worktree, or lifecycle status of an IDE session."""
    row = _require_session_access(db, session_id, principal, write=True)
    worktree_id = updates.get("worktree_id") if "worktree_id" in updates else None
    mission_id = updates.get("mission_id") if "mission_id" in updates else None
    _validate_project_refs(db, row.project_id, worktree_id=worktree_id, mission_id=mission_id)
    if "status" in updates and updates["status"] is not None:
        status_val = str(updates["status"]).strip()
        if status_val not in IDE_SESSION_STATUSES:
            raise ValidationFailed(
                f"status must be one of: {', '.join(IDE_SESSION_STATUSES)}",
                field="status",
            )
        row.status = status_val
        row.closed_at = utcnow() if status_val == "closed" else None
    for field in ("worktree_id", "mission_id", "host_os", "workspace_root", "active_view", "active_tab_id"):
        if field in updates:
            setattr(row, field, updates[field])
    if "layout_json" in updates and updates["layout_json"] is not None:
        row.layout_json = dict(updates["layout_json"])
    now = utcnow()
    row.last_seen_at = now
    row.updated_at = now
    db.commit()
    db.refresh(row)
    return session_json(row)


def get_tabs(
    db: Session,
    session_id: str,
    *,
    principal: Principal | None = None,
) -> dict[str, Any]:
    """Return ordered WorkspaceTab items for an IDE session."""
    row = _require_session_access(db, session_id, principal, write=False)
    tabs = list(
        db.scalars(
            select(WorkspaceTab)
            .where(WorkspaceTab.ide_session_id == row.id)
            .order_by(WorkspaceTab.position.asc(), WorkspaceTab.created_at.asc())
        )
    )
    return {
        "ide_session_id": row.id,
        "project_id": row.project_id,
        "active_tab_id": row.active_tab_id,
        "tabs": [tab_json(tab) for tab in tabs],
    }


def _build_workspace_tab(
    db: Session,
    row: IdeSession,
    idx: int,
    item: dict[str, Any],
    seen_ids: set[str],
    now: Any,
) -> WorkspaceTab:
    tab_kind = str(item.get("tab_kind") or "editor").strip().lower()
    if tab_kind not in VALID_TAB_KINDS:
        raise ValidationFailed(
            f"tab_kind must be one of: {', '.join(sorted(VALID_TAB_KINDS))}",
            field="tab_kind",
        )
    worktree_id = item.get("worktree_id")
    _validate_project_refs(db, row.project_id, worktree_id=worktree_id)
    raw_id = str(item.get("id") or "").strip()
    tab_id = raw_id[:64] if raw_id and raw_id not in seen_ids else new_id("tab")
    seen_ids.add(tab_id)
    pos = item.get("position")
    return WorkspaceTab(
        id=tab_id,
        ide_session_id=row.id,
        project_id=row.project_id,
        worktree_id=worktree_id,
        tab_kind=tab_kind,
        title=str(item.get("title") or "").strip()[:240],
        file_path=_clean_tab_path(str(item.get("file_path") or "")),
        view_id=str(item.get("view_id") or "").strip()[:64],
        position=int(pos) if isinstance(pos, int) else idx,
        pinned=bool(item.get("pinned", False)),
        dirty=bool(item.get("dirty", False)),
        state_json=dict(item.get("state_json") or {}),
        created_at=now,
        updated_at=now,
    )


def put_tabs(
    db: Session,
    session_id: str,
    tabs_in: list[dict[str, Any]],
    *,
    active_tab_id: str | None = None,
    principal: Principal | None = None,
) -> dict[str, Any]:
    """Replace the workspace tabs for an IDE session and optionally update active_tab_id."""
    if len(tabs_in) > MAX_TABS_PER_SESSION:
        raise ValidationFailed(f"at most {MAX_TABS_PER_SESSION} workspace tabs are allowed", field="tabs")
    row = _require_session_access(db, session_id, principal, write=True)
    db.execute(delete(WorkspaceTab).where(WorkspaceTab.ide_session_id == row.id))
    now = utcnow()
    created_ids: list[str] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(tabs_in):
        tab = _build_workspace_tab(db, row, idx, item, seen_ids, now)
        created_ids.append(tab.id)
        db.add(tab)
    if active_tab_id is not None:
        row.active_tab_id = active_tab_id or None
    elif row.active_tab_id and row.active_tab_id not in seen_ids:
        row.active_tab_id = created_ids[0] if created_ids else None
    row.last_seen_at = now
    row.updated_at = now
    db.commit()
    return get_tabs(db, row.id, principal=principal)

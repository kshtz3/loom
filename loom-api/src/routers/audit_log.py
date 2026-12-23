"""Append-only audit log query routes plus human-operator-only desktop audit events."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from audit import evidence
from lib.db import get_db
from lib.exceptions import AuthorizationError
from loom_common.logging_setup import request_id_var
from loom_common.redaction import redact_text
from models.ide import TerminalAuditLog
from rbac.sessions import Principal
from services import audit

router = APIRouter(tags=["audit"])

DESKTOP_AUDIT_ACTIONS: frozenset[str] = frozenset({
    "desktop.terminal.elevated_requested",
    "desktop.terminal.elevated",
    "desktop.terminal.elevated_denied",
    "desktop.workspace.trusted",
    "desktop.file.saved",
})


class ExportOut(BaseModel):
    """Evidence bundle export response."""

    format: str
    sha256: str
    record_count: int
    hmac_sha256: str | None
    content: str


class AuditEntryOut(BaseModel):
    """Serialized append-only audit log row."""

    id: int
    actor_user_id: str | None = None
    actor_agent_id: str | None = None
    action: str
    project_id: str | None = None
    target: str
    outcome: str
    request_id: str
    created_at: str


class DesktopEventIn(BaseModel):
    """Desktop host audit event payload restricted to allowlisted actions."""

    action: str = Field(min_length=1, max_length=120)
    project_id: str | None = Field(default=None, max_length=64)
    path: str = Field(default="", max_length=500)
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("action")
    @classmethod
    def _validate_action(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned not in DESKTOP_AUDIT_ACTIONS:
            allowed = ", ".join(sorted(DESKTOP_AUDIT_ACTIONS))
            raise ValueError(f"unsupported desktop audit action; expected one of: {allowed}")
        return cleaned


class DesktopEventOut(BaseModel):
    """Recorded desktop audit event summary."""

    id: int
    action: str
    actor_user_id: str
    project_id: str | None = None
    path: str
    target: str
    outcome: str
    details: dict[str, Any]


def _require_human_operator(request: Request) -> Principal:
    principal: Principal | None = getattr(request.state, "principal", None)
    if principal is None:
        raise AuthorizationError("authenticated human operator session required")
    if getattr(principal, "service", False):
        raise AuthorizationError("service principals cannot record desktop operator audit events")
    if getattr(principal, "agent_id", None) is not None:
        raise AuthorizationError("agent tokens cannot record desktop operator audit events")
    if str(principal.user_id).startswith(("service:", "agent:")):
        raise AuthorizationError("non-human caller cannot record desktop operator audit events")
    return principal


def _redact_details(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [_redact_details(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _redact_details(v) for k, v in value.items()}
    return value


@router.get(
    "/api/audit/export",
    response_model=ExportOut,
    summary="Export an evidence bundle with a SHA-256 manifest",
)
def export_audit(
    format: str = Query(default="jsonl", pattern="^(jsonl|csv)$"),
    project_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Export an evidence bundle with SHA-256 and optional HMAC signature."""
    bundle, signature = evidence.build(db, format, project_id, since, until)
    return {
        "format": bundle.format,
        "sha256": bundle.sha256,
        "record_count": bundle.record_count,
        "hmac_sha256": signature,
        "content": bundle.data.decode("utf-8"),
    }


@router.get(
    "/api/audit",
    response_model=list[AuditEntryOut],
    summary="Query the append-only audit log, newest first",
)
def list_audit(
    actor: str | None = None,
    project_id: str | None = None,
    action: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    before_id: int | None = None,
    limit: int = Query(default=100, ge=1, le=audit.MAX_PAGE),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Query append-only audit entries newest first."""
    rows = audit.query(
        db,
        actor=actor,
        project_id=project_id,
        action=action,
        since=since,
        until=until,
        before_id=before_id,
        limit=limit,
    )
    return [audit.entry_json(row) for row in rows]


def _record_terminal_audit_if_needed(
    db: Session,
    body: DesktopEventIn,
    principal: Principal,
    clean_path: str,
    clean_details: dict[str, Any],
    outcome: str,
) -> None:
    if not body.action.startswith("desktop.terminal."):
        return
    rid = request_id_var.get() or ""
    term_id = clean_details.get("terminal_session_id")
    ide_id = clean_details.get("ide_session_id")
    approved_by = (
        str(clean_details.get("approved_by") or principal.user_id)[:120]
        if outcome != "denied"
        else None
    )
    db.add(
        TerminalAuditLog(
            project_id=body.project_id,
            terminal_session_id=str(term_id)[:32] if term_id else None,
            ide_session_id=str(ide_id)[:64] if ide_id else None,
            user_id=principal.user_id,
            host_kind="local_pty",
            action=body.action[:80],
            command=str(clean_details.get("command") or "")[:1000],
            cwd=clean_path or str(clean_details.get("cwd") or "")[:500],
            elevated=True,
            approved_by=approved_by,
            outcome=outcome,
            metadata_json=clean_details,
            request_id=rid[:64],
        )
    )
    db.commit()


@router.post(
    "/api/audit/desktop-event",
    status_code=201,
    response_model=DesktopEventOut,
    summary="Record a desktop host security or workspace event for an authenticated human operator",
)
def record_desktop_event(
    body: DesktopEventIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Record allowlisted desktop host events strictly for authenticated human operators."""
    principal = _require_human_operator(request)
    clean_path = redact_text(body.path.strip())[:500]
    clean_details = _redact_details(body.details) if isinstance(body.details, dict) else {}
    raw_target = clean_path or str(
        clean_details.get("cwd") or clean_details.get("reason") or body.action
    )
    target = redact_text(raw_target)[:240]
    outcome = "denied" if body.action == "desktop.terminal.elevated_denied" else "success"
    entry_id = audit.record(
        body.action,
        actor_user_id=principal.user_id,
        project_id=body.project_id,
        target=target,
        outcome=outcome,
    )
    _record_terminal_audit_if_needed(db, body, principal, clean_path, clean_details, outcome)
    return {
        "id": entry_id,
        "action": body.action,
        "actor_user_id": principal.user_id,
        "project_id": body.project_id,
        "path": clean_path,
        "target": target,
        "outcome": outcome,
        "details": clean_details,
    }

"""Append-only audit log: one write function and read-only filtered queries.

The module exposes no update or delete function. On PostgreSQL every write runs in its own
transaction under the restricted `loom_audit_writer` role (INSERT and SELECT only), so even a
coding mistake here cannot alter history; the baseline migration also installs a trigger that
rejects UPDATE, DELETE and TRUNCATE.
"""
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from lib.db import session_scope
from loom_common.logging_setup import request_id_var
from models.audit_log import AuditLog

AUDIT_ROLE = "loom_audit_writer"
MAX_PAGE = 500
OUTCOMES = ("success", "denied", "failure")


def record(action: str, *, actor_user_id: str | None = None, actor_agent_id: str | None = None,
           project_id: str | None = None, target: str = "", outcome: str = "success",
           request_id: str | None = None) -> int:
    """Append one audit entry in its own transaction and return its id."""
    if not action:
        raise ValueError("action is required")
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {OUTCOMES}")
    rid = request_id if request_id is not None else (request_id_var.get() or "")
    entry = AuditLog(
        actor_user_id=actor_user_id, actor_agent_id=actor_agent_id, action=action[:120],
        project_id=project_id, target=target[:240], outcome=outcome,
        request_id=rid[:64],
    )
    with session_scope() as session:
        if session.get_bind().dialect.name == "postgresql":
            session.execute(text(f"SET LOCAL ROLE {AUDIT_ROLE}"))
        session.add(entry)
        session.flush()
        return entry.id


def query(db: Session, *, actor: str | None = None, project_id: str | None = None,
          action: str | None = None, since: datetime | None = None, until: datetime | None = None,
          before_id: int | None = None, limit: int = 100) -> list[AuditLog]:
    """Return entries newest first. `actor` matches a user id or an agent id.

    Paging is by `before_id` (keyset), so deep pages stay as cheap as the first one.
    """
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(max(1, min(limit, MAX_PAGE)))
    if actor:
        stmt = stmt.where((AuditLog.actor_user_id == actor) | (AuditLog.actor_agent_id == actor))
    if project_id:
        stmt = stmt.where(AuditLog.project_id == project_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if since:
        stmt = stmt.where(AuditLog.created_at >= since)
    if until:
        stmt = stmt.where(AuditLog.created_at < until)
    if before_id:
        stmt = stmt.where(AuditLog.id < before_id)
    return list(db.scalars(stmt))


def entry_json(row: AuditLog) -> dict:
    return {
        "id": row.id, "actor_user_id": row.actor_user_id, "actor_agent_id": row.actor_agent_id,
        "action": row.action, "project_id": row.project_id, "target": row.target,
        "outcome": row.outcome, "request_id": row.request_id, "created_at": row.created_at.isoformat(),
    }

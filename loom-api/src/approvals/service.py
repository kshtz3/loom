"""Approval lifecycle: request, decide, expire.

A High-risk operation creates a pending Approval and does not run. The operator grants or denies it,
and the decision records who decided, when and why. An undecided Approval expires after the
configured timeout (24 hours by default) and the operation is aborted. A project may require
separation of duties, so the identity that asked cannot decide.
"""
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from approvals import project_delete, risk
from approvals import skill_version_promote
from lib.exceptions import AuthorizationError, ConflictError, NotFoundError, ValidationFailed
from lib.timeutil import iso, new_id, utcnow
from models.coordination import Approval
from models.project import Project
from models.work import Task
from registry import service as registry, transitions
from services import audit, events, isolation, settings_store
from workflow import checkpoints

GRANTED, DENIED, EXPIRED = "granted", "denied", "expired"
DECISIONS = {"grant": GRANTED, "deny": DENIED}
SYSTEM_ACTOR = "system"
MAX_REASON = 2000

Executor = Callable[[Session, Approval], dict[str, Any]]
# (operation, target kind) to the function that carries out a granted approval.
EXECUTORS: dict[tuple[str, str], Executor] = {
    (project_delete.OPERATION, project_delete.KIND): project_delete.execute,
    (skill_version_promote.OPERATION, skill_version_promote.KIND): skill_version_promote.execute,
}


def status_of(row: Approval) -> str:
    return row.decision or "pending"


def approval_json(row: Approval) -> dict[str, Any]:
    return {"id": row.id, "project_id": row.project_id, "task_id": row.task_id,
            "operation": row.operation, "target": row.target, "risk_class": row.risk_class,
            "status": status_of(row), "requested_by": row.requested_by, "decided_by": row.decided_by,
            "decision": row.decision, "reason": row.reason, "requested_at": iso(row.requested_at),
            "decided_at": iso(row.decided_at), "expires_at": iso(row.expires_at)}


def get(db: Session, approval_id: str) -> Approval:
    row = db.get(Approval, approval_id)
    if row is None:
        raise NotFoundError(f"approval {approval_id} not found")
    return row


def list_approvals(db: Session, project_id: str | None = None, status: str | None = None,
                   allowed: set[str] | None = None, limit: int = 200) -> list[dict[str, Any]]:
    query = select(Approval).order_by(Approval.requested_at.desc()).limit(max(1, min(limit, 500)))
    if allowed is not None:
        query = query.where(Approval.project_id.in_(allowed))
    if project_id:
        query = query.where(Approval.project_id == project_id)
    if status == "pending":
        query = query.where(Approval.decision.is_(None))
    elif status:
        query = query.where(Approval.decision == status)
    return [approval_json(r) for r in db.scalars(query)]


def _block_task(db: Session, task: Task, approval_id: str) -> None:
    """Pause the workflow of the task that asked for the operation."""
    if transitions.is_legal(task.status, "blocked"):
        registry.transition(db, task, "blocked", SYSTEM_ACTOR, f"waits for approval {approval_id}")


def _release_task(db: Session, approval: Approval, granted: bool) -> None:
    """Resume the task on a grant. After a denial or an expiry the task stays blocked."""
    task = db.get(Task, approval.task_id) if approval.task_id else None
    if task is not None and granted and task.status == "blocked":
        registry.transition(db, task, "ready", SYSTEM_ACTOR, f"approval {approval.id} granted")
    if approval.task_id:
        checkpoints.settle_pause(db, checkpoints.TASK, approval.task_id, approval.id, approval.decision or "")


def _pending_for(db: Session, project_id: str, operation: str, target: str) -> Approval | None:
    query = select(Approval).where(Approval.project_id == project_id, Approval.operation == operation,
                                   Approval.target == target, Approval.decision.is_(None))
    return db.scalars(query.order_by(Approval.requested_at.desc())).first()


def _is_expired(row: Approval, now: datetime) -> bool:
    return row.decision is None and row.expires_at is not None and row.expires_at <= now


def _expire(db: Session, row: Approval, now: datetime) -> None:
    """Mark one pending approval expired. The caller commits."""
    row.decision, row.decided_by, row.decided_at = EXPIRED, SYSTEM_ACTOR, now
    row.reason = row.reason or "not decided before the timeout"
    _release_task(db, row, granted=False)
    events.record(db, "approval.expired", f"Approval for {row.operation} on {row.target or row.project_id} expired",
                  actor=SYSTEM_ACTOR, project_id=row.project_id, data={"approval_id": row.id})


def request(db: Session, *, project_id: str, operation: str, requested_by: str, target: str = "",
            task_id: str | None = None, reason: str = "") -> Approval:
    """Create a pending Approval for a High-risk operation, or return the one already pending."""
    isolation.require_project(db, project_id)
    if task_id:
        isolation.require_task_in(db, project_id, task_id)
    now = utcnow()
    existing = _pending_for(db, project_id, operation, target)
    if existing is not None and not _is_expired(existing, now):
        return existing
    if existing is not None:
        _expire(db, existing, now)
    hours = int(settings_store.get(db, "approval_timeout_hours"))
    row = Approval(id=new_id("ap"), project_id=project_id, task_id=task_id, operation=operation,
                   target=target[:240], risk_class=risk.classify(db, operation),
                   requested_by=requested_by[:120], reason=reason[:MAX_REASON], requested_at=now,
                   expires_at=now + timedelta(hours=hours))
    db.add(row)
    db.flush()
    if task_id:
        _block_task(db, db.get(Task, task_id), row.id)
        checkpoints.pause(db, checkpoints.TASK, task_id, row.id)
    events.record(db, "approval.requested", f"Approval needed: {operation} on {target or project_id}",
                  actor=requested_by, project_id=project_id,
                  data={"approval_id": row.id, "operation": operation, "target": target,
                        "risk_class": row.risk_class, "expires_at": iso(row.expires_at)})
    db.commit()
    audit.record("approval.requested", actor_user_id=requested_by, project_id=project_id,
                 target=f"{row.id}:{operation}:{target}")
    return row


def _check_decider(db: Session, row: Approval, decider: str) -> None:
    project = db.get(Project, row.project_id)
    if project is not None and project.separation_of_duties and decider == row.requested_by:
        audit.record("approval.decide", actor_user_id=decider, project_id=row.project_id,
                     target=row.id, outcome="denied")
        raise AuthorizationError("this project requires a different identity to decide the approval")


def decide(db: Session, approval_id: str, decision: str, decider: str, reason: str = "") -> dict[str, Any]:
    """Grant or deny a pending Approval. A grant carries out the guarded operation."""
    if decision not in DECISIONS:
        raise ValidationFailed(f"decision must be one of {', '.join(DECISIONS)}", field="decision")
    row = db.get(Approval, approval_id, with_for_update=True)
    if row is None:
        raise NotFoundError(f"approval {approval_id} not found")
    now = utcnow()
    if _is_expired(row, now):
        _expire(db, row, now)
        db.commit()
    if row.decision is not None:
        db.rollback()
        raise ConflictError(f"approval {approval_id} is already {row.decision}")
    _check_decider(db, row, decider)
    outcome = DECISIONS[decision]
    row.decision, row.decided_by, row.decided_at, row.reason = outcome, decider[:120], now, reason[:MAX_REASON]
    _release_task(db, row, granted=outcome == GRANTED)
    events.record(db, f"approval.{outcome}", f"Approval {outcome}: {row.operation} on {row.target or row.project_id}",
                  actor=decider, project_id=row.project_id, data={"approval_id": row.id, "reason": row.reason})
    db.commit()
    audit.record(f"approval.{outcome}", actor_user_id=decider, project_id=row.project_id,
                 target=f"{row.id}:{row.operation}:{row.target}")
    view = approval_json(row)
    if outcome == GRANTED:
        view["result"] = _carry_out(db, row)
    return view


def _carry_out(db: Session, row: Approval) -> dict[str, Any]:
    kind = row.target.partition(":")[0]
    executor = EXECUTORS.get((row.operation, kind))
    if executor is None:
        return {"executed": False}
    return {"executed": True, **executor(db, row)}


def expire_due(db: Session) -> int:
    """Expire every pending Approval past its deadline. Returns how many expired."""
    now = utcnow()
    rows = list(db.scalars(select(Approval).where(Approval.decision.is_(None), Approval.expires_at <= now)
                           .with_for_update(skip_locked=True)))
    for row in rows:
        _expire(db, row, now)
    db.commit()
    for row in rows:
        audit.record("approval.expired", actor_user_id=SYSTEM_ACTOR, project_id=row.project_id,
                     target=f"{row.id}:{row.operation}:{row.target}")
    return len(rows)

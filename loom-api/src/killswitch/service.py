"""Kill switch activation and release: durable state, mirror, side effects and audit entries.

Order inside `activate`: persist to Postgres and commit, mirror to Valkey (this is the instant the
hot-path checks start refusing), then for a stop revoke sessions and cancel running work, then record
the event and the audit entry. The elapsed time is returned as `propagation_ms` so every activation
carries its own latency measurement (BR-KILL-001.2).
"""
import logging
import time
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from killswitch import state
from lib.exceptions import NotFoundError, ValidationFailed
from lib.timeutil import utcnow
from models.agent import Agent
from models.coordination import KillSwitchState
from models.identity import UserSession
from models.project import Project
from models.run import Run
from services import audit, events, runs

logger = logging.getLogger(__name__)

ACTIVE_RUNS = state.LIVE_RUNS
AUDIT_ACTIVATE = "killswitch.activate"
AUDIT_RELEASE = "killswitch.release"


def _require_target(db: Session, scope: str, ident: str) -> None:
    if scope == "project" and db.get(Project, ident) is None:
        raise NotFoundError(f"project {ident} not found", field="scope_id")
    if scope == "agent" and db.get(Agent, ident) is None:
        raise NotFoundError(f"agent {ident} not found", field="scope_id")


def _upsert(db: Session, scope: str, ident: str, active: bool, mode: str, actor: str) -> KillSwitchState:
    row = db.get(KillSwitchState, (scope, ident), with_for_update=True)
    if row is None:
        row = KillSwitchState(scope=scope, scope_id=ident)
        db.add(row)
    row.active = active
    if active:
        row.mode, row.activated_by, row.activated_at = mode, actor[:120], utcnow()
    return row


def _scoped_run_ids(db: Session, scope: str, ident: str) -> list[str]:
    query = select(Run.id).where(Run.status.in_(ACTIVE_RUNS))
    if scope == "project":
        query = query.where(Run.project_id == ident)
    elif scope == "agent":
        query = query.where(Run.agent_id == ident)
    return list(db.scalars(query))


def revoke_all_sessions(db: Session) -> int:
    """Revoke every live login session. Returns how many were live."""
    result = db.execute(update(UserSession).where(UserSession.revoked_at.is_(None)).values(revoked_at=utcnow()))
    db.commit()
    return int(result.rowcount or 0)


def _cancel_runs(db: Session, scope: str, ident: str, actor: str) -> int:
    """Cancel in-scope runs and return their tasks to ready. The runner stops the processes on its next poll."""
    cancelled = 0
    for run_id in _scoped_run_ids(db, scope, ident):
        try:
            runs.cancel(db, run_id, actor=actor, requeue=True)
            cancelled += 1
        except Exception:  # noqa: BLE001 - one bad run must not leave the others running
            db.rollback()
            logger.exception("kill switch could not cancel run %s", run_id)
    return cancelled


def _stop_effects(db: Session, scope: str, ident: str, actor: str) -> dict[str, int]:
    sessions = revoke_all_sessions(db) if scope == state.PLATFORM else 0
    return {"sessions_revoked": sessions, "runs_cancelled": _cancel_runs(db, scope, ident, actor)}


def _audit_project(scope: str, ident: str) -> str | None:
    return ident if scope == "project" else None


def activate(db: Session, scope: str, scope_id: str | None, mode: str, actor: str) -> dict[str, Any]:
    """Activate a pause or stop. Re-activating an active scope changes its mode."""
    started = time.monotonic()
    ident = state.normalize(scope, scope_id)
    if mode not in state.MODES:
        raise ValidationFailed(f"mode must be one of {', '.join(state.MODES)}", field="mode")
    _require_target(db, scope, ident)
    _upsert(db, scope, ident, True, mode, actor)
    db.commit()
    mirrored = state.mirror(scope, ident, True, mode)
    effects = _stop_effects(db, scope, ident, actor) if mode == "stop" else {}
    label = scope if scope == state.PLATFORM else f"{scope} {ident}"
    events.record(db, "killswitch.activated", f"Kill switch {mode} activated for {label}", actor=actor,
                  project_id=_audit_project(scope, ident), data={"scope": scope, "scope_id": ident, "mode": mode})
    db.commit()
    audit.record(AUDIT_ACTIVATE, actor_user_id=actor, project_id=_audit_project(scope, ident),
                 target=f"{state.field_name(scope, ident)}:{mode}")
    elapsed = int((time.monotonic() - started) * 1000)
    return {"scope": scope, "scope_id": ident, "mode": mode, "active": True, "mirrored": mirrored,
            "propagation_ms": elapsed, **effects}


def release(db: Session, scope: str, scope_id: str | None, actor: str) -> dict[str, Any]:
    """Release a switch so dispatch, claims, spawns and model calls resume. A no-op when it is not active."""
    ident = state.normalize(scope, scope_id)
    row = db.get(KillSwitchState, (scope, ident), with_for_update=True)
    if row is None or not row.active:
        db.rollback()
        return {"scope": scope, "scope_id": ident, "active": False, "changed": False}
    mode = row.mode
    row.active = False
    db.commit()
    mirrored = state.mirror(scope, ident, False, mode)
    label = scope if scope == state.PLATFORM else f"{scope} {ident}"
    events.record(db, "killswitch.released", f"Kill switch released for {label}", actor=actor,
                  project_id=_audit_project(scope, ident), data={"scope": scope, "scope_id": ident})
    db.commit()
    audit.record(AUDIT_RELEASE, actor_user_id=actor, project_id=_audit_project(scope, ident),
                 target=f"{state.field_name(scope, ident)}:{mode}")
    return {"scope": scope, "scope_id": ident, "active": False, "changed": True, "mirrored": mirrored}


def summary(db: Session) -> dict[str, Any]:
    """Status payload: the platform switch, and the active project and agent switches."""
    rows = state.list_states(db)
    platform = next((r for r in rows if r["scope"] == state.PLATFORM), None)
    return {"platform": platform, "projects": [r for r in rows if r["scope"] == "project"],
            "agents": [r for r in rows if r["scope"] == "agent"]}


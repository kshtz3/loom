"""Budgets per project, Mission, Credential and Attempt, with warning and stop thresholds.

Each scope keeps one counter row in `budgets`, updated in the same transaction as the ledger row,
so a call that reaches the limit marks the scope stopped before the next `check_call` can read it.
That is well inside the 5 second stop requirement. Project and credential limits live in the
existing `projects.budget_cents` and `credentials.budget_cents` columns; Mission and Attempt limits
live in `budgets.limit_cents`. A credential counter covers one usage window (midnight UTC), the same
window that credential selection uses for headroom.
"""
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from containers.cell_quota import CellLedger, CellLimits, limits_from_credential, reserve_for_cell
from credentials.service import usage_window
from lib.exceptions import LoomError, NotFoundError, ValidationFailed
from lib.timeutil import aware, iso, utcnow
from metering import cost
from models.coordination import Attempt
from models.credential import Credential
from models.project import Project
from models.usage import BUDGET_SCOPES, Budget
from models.work import Mission, Task
from services import audit, events

DEFAULT_WARN_PERCENT = 80


class BudgetExceeded(LoomError):
    """A budget limit is reached, so new model calls for that scope are refused."""

    status_code = 429
    code = "budget_exceeded"


@dataclass
class Decision:
    """Outcome of a pre-call check. `blocked_by` names the first scope at its limit."""

    allowed: bool = True
    blocked_by: dict | None = None
    scopes: list[dict] = field(default_factory=list)


def limit_for(db: Session, scope: str, scope_id: str, row: Budget | None = None) -> int | None:
    """The limit in cents for a scope, or None when the scope is unbudgeted."""
    if scope == "project":
        project = db.get(Project, scope_id)
        return project.budget_cents if project else None
    if scope == "credential":
        credential = db.get(Credential, scope_id)
        return credential.budget_cents if credential else None
    row = row or db.get(Budget, (scope, scope_id))
    return row.limit_cents if row else None


def _spent(row: Budget | None, now: datetime) -> int:
    """Spend in the current counter period; a credential counter from an earlier window counts as zero."""
    if row is None:
        return 0
    if row.scope == "credential" and (row.window_start is None or aware(row.window_start) != usage_window(now)):
        return 0
    return row.spent_microcents


def scope_status(db: Session, scope: str, scope_id: str, now: datetime | None = None) -> dict:
    """Limit, spend and alert state for one scope."""
    moment = now or utcnow()
    row = db.get(Budget, (scope, scope_id))
    limit = limit_for(db, scope, scope_id, row)
    spent = _spent(row, moment)
    stopped = limit is not None and spent >= cost.limit_microcents(limit)
    return {"scope": scope, "scope_id": scope_id, "limit_cents": limit,
            "warn_percent": row.warn_percent if row else DEFAULT_WARN_PERCENT,
            "spent_cents": cost.to_cents(spent), "spent_microcents": spent, "stopped": stopped,
            "warned_at": iso(row.warned_at) if row else None,
            "stopped_at": iso(row.stopped_at) if row else None}


def check_call(db: Session, *, project_id: str, mission_id: str | None = None,
               credential_id: str | None = None, attempt_id: str | None = None,
               now: datetime | None = None) -> Decision:
    """Decide whether a new model call may start. Pass every scope the call belongs to."""
    pairs = [("project", project_id), ("mission", mission_id), ("credential", credential_id),
             ("attempt", attempt_id)]
    decision = Decision()
    for scope, scope_id in pairs:
        if not scope_id:
            continue
        status = scope_status(db, scope, scope_id, now)
        decision.scopes.append(status)
        if status["stopped"] and decision.allowed:
            decision.allowed = False
            decision.blocked_by = {"scope": scope, "scope_id": scope_id}
    return decision


def reserve_cell_for_credential(
    db: Session,
    project_id: str,
    credential_id: str | None,
    *,
    ledger: CellLedger | None = None,
) -> tuple[bool, str | None]:
    """Check and reserve one gateway admission unit in the credential cell's Valkey ledger."""
    if not credential_id:
        return True, None
    cred = db.get(Credential, credential_id) if db is not None and hasattr(db, "get") else None
    limits = (
        limits_from_credential({
            "request_limit": cred.request_limit,
            "token_limit": cred.token_limit,
            "budget_cents": cred.budget_cents,
        })
        if cred is not None
        else CellLimits()
    )
    return reserve_for_cell(project_id, credential_id, limits, ledger=ledger)


def require_budget(db: Session, **scopes: str | None) -> None:
    """Raise BudgetExceeded when any scope of the call is at its limit."""
    decision = check_call(db, **scopes)
    if not decision.allowed:
        blocked = decision.blocked_by or {}
        raise BudgetExceeded(f"budget limit reached for {blocked.get('scope')} {blocked.get('scope_id')}")


def _row(db: Session, scope: str, scope_id: str, project: Project | None, now: datetime) -> Budget:
    """Lock the counter row for a scope, creating it on first use."""
    stmt = select(Budget).where(Budget.scope == scope, Budget.scope_id == scope_id).with_for_update()
    row = db.scalar(stmt)
    if row is not None:
        return row
    seed = project.budget_spent_cents * cost.MICRO if project else 0
    try:
        with db.begin_nested():
            db.add(Budget(scope=scope, scope_id=scope_id, spent_microcents=seed, warn_percent=DEFAULT_WARN_PERCENT,
                          updated_at=now))
    except IntegrityError:
        pass
    return db.scalars(stmt).one()


def _alert(db: Session, kind: str, status: dict, project_id: str) -> dict:
    summary = (f"budget {kind} for {status['scope']} {status['scope_id']}: "
               f"{status['spent_cents']} of {status['limit_cents']} cents")
    events.record(db, f"budget.{kind}", summary, actor="metering", project_id=project_id,
                  data={k: status[k] for k in ("scope", "scope_id", "limit_cents", "spent_cents", "warn_percent")})
    return {"kind": kind, "scope": status["scope"], "scope_id": status["scope_id"]}


def _apply_alerts(db: Session, row: Budget, limit: int | None, project_id: str | None, now: datetime) -> list[dict]:
    """Set warned_at and stopped_at on first crossing and record one event per crossing."""
    if limit is None:
        return []
    alerts, spent = [], row.spent_microcents
    if row.warned_at is None and cost.percent_reached(spent, limit, row.warn_percent):
        row.warned_at = now
        alerts.append("warning")
    if row.stopped_at is None and spent >= cost.limit_microcents(limit):
        row.stopped_at = now
        alerts.append("exceeded")
    if not alerts:
        return []
    status = scope_status(db, row.scope, row.scope_id, now)
    status["spent_cents"] = cost.to_cents(spent)
    return [_alert(db, kind, status, project_id) for kind in alerts]


def accrue(db: Session, scope: str, scope_id: str, microcents: int, project_id: str,
           now: datetime | None = None) -> list[dict]:
    """Add a known call cost to a scope counter and return any alerts it raised. Does not commit."""
    moment = now or utcnow()
    project = db.get(Project, scope_id) if scope == "project" else None
    row = _row(db, scope, scope_id, project, moment)
    if scope == "credential" and (row.window_start is None or aware(row.window_start) != usage_window(moment)):
        row.window_start, row.spent_microcents = usage_window(moment), 0
        row.warned_at = row.stopped_at = None
    row.spent_microcents += microcents
    if project is not None:
        project.budget_spent_cents = cost.to_cents(row.spent_microcents)
    return _apply_alerts(db, row, limit_for(db, scope, scope_id, row), project_id, moment)


def validate_scope(db: Session, scope: str, scope_id: str, project_id: str | None) -> str | None:
    """Confirm the scope exists and belongs to `project_id`; return the owning project id."""
    if scope not in BUDGET_SCOPES:
        raise ValidationFailed(f"scope must be one of {', '.join(BUDGET_SCOPES)}", field="scope")
    if scope == "credential":
        if db.get(Credential, scope_id) is None:
            raise NotFoundError(f"credential {scope_id} not found")
        return project_id
    if not project_id:
        raise ValidationFailed(f"project_id is required for the {scope} scope", field="project_id")
    if scope == "project":
        owner = scope_id if db.get(Project, scope_id) else None
    elif scope == "mission":
        mission = db.get(Mission, scope_id)
        owner = mission.project_id if mission else None
    else:
        attempt = db.get(Attempt, scope_id)
        task = db.get(Task, attempt.task_id) if attempt else None
        owner = task.project_id if task else None
    if owner is None:
        raise NotFoundError(f"{scope} {scope_id} not found")
    if owner != project_id:
        raise ValidationFailed(f"{scope} {scope_id} does not belong to project {project_id}", field="project_id")
    return owner


def set_budget(db: Session, scope: str, scope_id: str, *, limit_cents: int | None,
               warn_percent: int | None = None, project_id: str | None = None,
               actor: str | None = None) -> dict:
    """Set or clear a limit and optionally the warning threshold, then re-evaluate alert state."""
    owner = validate_scope(db, scope, scope_id, project_id)
    if limit_cents is not None and limit_cents < 0:
        raise ValidationFailed("limit_cents must not be negative", field="limit_cents")
    if warn_percent is not None and not 1 <= warn_percent <= 100:
        raise ValidationFailed("warn_percent must be between 1 and 100", field="warn_percent")
    now = utcnow()
    project = db.get(Project, scope_id) if scope == "project" else None
    row = _row(db, scope, scope_id, project, now)
    if warn_percent is not None:
        row.warn_percent = warn_percent
    if scope == "project":
        project.budget_cents = limit_cents
    elif scope == "credential":
        db.get(Credential, scope_id).budget_cents = limit_cents
    else:
        row.limit_cents = limit_cents
    row.warned_at = row.stopped_at = None
    _apply_alerts(db, row, limit_for(db, scope, scope_id, row), owner, now)
    db.commit()
    audit.record("budget.set", actor_user_id=actor, project_id=owner, target=f"{scope}:{scope_id} {limit_cents}")
    return scope_status(db, scope, scope_id, now)

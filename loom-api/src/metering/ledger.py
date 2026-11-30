"""Per-call usage ledger: record a call, attribute it, accrue budgets and report roll-ups.

`record_call` is the one entry point the gateway uses (see `routers/usage.py`). A call is
attributed to project, Task, Mission, Attempt, agent and credential. A Sub_Agent call carries the
ids of its ancestors in `parent_agent_ids` (root first), so an agent total includes every
descendant and the parent, Task, Mission and project totals add up exactly (integer microcents).
"""
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from credentials.service import usage_window
from lib.exceptions import NotFoundError, ValidationFailed
from lib.timeutil import iso, new_id, utcnow
from metering import budgets, cost, window
from models.coordination import Attempt
from models.credential import Credential, CredentialUsage
from models.model_registry import ModelRegistryEntry
from models.project import Project
from models.usage import UsageLedger
from models.work import Task

GROUP_COLUMNS = {"project": UsageLedger.project_id, "agent": UsageLedger.agent_id,
                 "model": UsageLedger.model, "credential": UsageLedger.credential_id,
                 "task": UsageLedger.task_id, "mission": UsageLedger.mission_id,
                 "provider": UsageLedger.provider}
TOTAL_SCOPES = ("project", "task", "mission", "attempt", "credential", "agent")


@dataclass
class CallUsage:
    """One model call as reported by the gateway."""

    project_id: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    provider: str = ""
    model: str = ""
    credential_id: str | None = None
    task_id: str | None = None
    mission_id: str | None = None
    attempt_id: str | None = None
    agent_id: str | None = None
    parent_agent_ids: list[str] = field(default_factory=list)
    call_id: str | None = None


def ledger_view(row: UsageLedger) -> dict:
    return {"id": row.id, "call_id": row.call_id, "project_id": row.project_id, "task_id": row.task_id,
            "mission_id": row.mission_id, "attempt_id": row.attempt_id, "agent_id": row.agent_id,
            "credential_id": row.credential_id, "provider": row.provider, "model": row.model,
            "input_tokens": row.input_tokens, "output_tokens": row.output_tokens,
            "latency_ms": row.latency_ms, "cost_microcents": row.cost_microcents,
            "cost_cents": None if row.cost_microcents is None else cost.to_cents(row.cost_microcents),
            "cost_known": row.cost_microcents is not None, "created_at": iso(row.created_at)}


def lineage_text(agent_id: str | None, parents: list[str]) -> str:
    """Comma-delimited ancestor chain ending in the agent, such as `,root,child,`."""
    chain = [*parents, *([agent_id] if agent_id else [])]
    if any("," in item or not item for item in chain):
        raise ValidationFailed("agent ids must be non-empty and contain no comma", field="agent_id")
    return f",{','.join(chain)}," if chain else ""


def _attribute(db: Session, call: CallUsage) -> None:
    """Fill Task and Mission from the Attempt or Task and reject references outside the project."""
    if db.get(Project, call.project_id) is None:
        raise NotFoundError(f"project {call.project_id} not found")
    if call.attempt_id:
        attempt = db.get(Attempt, call.attempt_id)
        if attempt is None or (call.task_id and attempt.task_id != call.task_id):
            raise ValidationFailed("attempt does not exist or belongs to another task", field="attempt_id")
        call.task_id = attempt.task_id
    if call.task_id:
        task = db.get(Task, call.task_id)
        if task is None or task.project_id != call.project_id:
            raise ValidationFailed("task does not exist in this project", field="task_id")
        if call.mission_id and call.mission_id != task.mission_id:
            raise ValidationFailed("mission does not match the task", field="mission_id")
        call.mission_id = task.mission_id
    if call.credential_id and db.get(Credential, call.credential_id) is None:
        raise ValidationFailed("credential does not exist", field="credential_id")


def price_cost(db: Session, call: CallUsage) -> int | None:
    """Cost from the Model_Registry price; None when the model or its price is unknown."""
    entry = db.scalar(select(ModelRegistryEntry).where(ModelRegistryEntry.provider == call.provider,
                                                       ModelRegistryEntry.identifier == call.model))
    prices = (entry.input_price_per_mtok, entry.output_price_per_mtok) if entry else (None, None)
    return cost.call_cost_microcents(call.input_tokens, call.output_tokens, *prices)


def _mirror_credential(db: Session, call: CallUsage, microcents: int | None, now: datetime) -> None:
    """Add the call to the credential's daily `credential_usage` row (requests, tokens, cost)."""
    start = usage_window(now)
    row = db.scalar(select(CredentialUsage).where(CredentialUsage.credential_id == call.credential_id,
                                                  CredentialUsage.window_start == start).with_for_update())
    if row is None:
        row = CredentialUsage(credential_id=call.credential_id, window_start=start,
                              requests=0, tokens=0, cost_cents=0)
        db.add(row)
    row.requests += 1
    row.tokens += call.input_tokens + call.output_tokens
    if microcents is not None:
        counter = budgets.scope_status(db, "credential", call.credential_id, now)
        row.cost_cents = counter["spent_cents"]


def _accrue_all(db: Session, call: CallUsage, microcents: int, now: datetime) -> list[dict]:
    targets = [("project", call.project_id), ("mission", call.mission_id),
               ("credential", call.credential_id), ("attempt", call.attempt_id)]
    alerts: list[dict] = []
    for scope, scope_id in targets:
        if scope_id:
            alerts += budgets.accrue(db, scope, scope_id, microcents, call.project_id, now)
    return alerts


def record_call(db: Session, call: CallUsage, now: datetime | None = None) -> dict:
    """Persist one call, accrue every budget scope it belongs to and mirror the credential counters.

    Returns the ledger view plus `alerts` (warnings or limit crossings raised by this call) and
    `duplicate` (true when `call_id` was recorded before, in which case nothing is added).
    """
    if call.call_id:
        existing = db.scalar(select(UsageLedger).where(UsageLedger.call_id == call.call_id))
        if existing is not None:
            return {**ledger_view(existing), "alerts": [], "duplicate": True}
    moment = now or utcnow()
    _attribute(db, call)
    microcents = price_cost(db, call)
    row = UsageLedger(id=new_id("use"), call_id=call.call_id, project_id=call.project_id,
                      task_id=call.task_id, mission_id=call.mission_id, attempt_id=call.attempt_id,
                      agent_id=call.agent_id, agent_lineage=lineage_text(call.agent_id, call.parent_agent_ids),
                      credential_id=call.credential_id, provider=call.provider, model=call.model,
                      input_tokens=call.input_tokens, output_tokens=call.output_tokens,
                      latency_ms=call.latency_ms, cost_microcents=microcents, created_at=moment)
    db.add(row)
    alerts = _accrue_all(db, call, microcents, moment) if microcents is not None else []
    if call.credential_id:
        _mirror_credential(db, call, microcents, moment)
    db.commit()
    if call.credential_id:
        window.add(call.credential_id, row.id, call.input_tokens + call.output_tokens, microcents)
    return {**ledger_view(row), "alerts": alerts, "duplicate": False}


def _aggregate_columns() -> list:
    return [func.count(UsageLedger.id), func.coalesce(func.sum(UsageLedger.input_tokens), 0),
            func.coalesce(func.sum(UsageLedger.output_tokens), 0),
            func.coalesce(func.sum(UsageLedger.cost_microcents), 0),
            func.count(UsageLedger.id) - func.count(UsageLedger.cost_microcents),
            func.coalesce(func.avg(UsageLedger.latency_ms), 0)]


def _aggregate_view(values: tuple) -> dict:
    calls, tokens_in, tokens_out, micro, unknown, latency = values
    return {"calls": int(calls), "input_tokens": int(tokens_in), "output_tokens": int(tokens_out),
            "cost_microcents": int(micro), "cost_cents": cost.to_cents(int(micro)),
            "unknown_cost_calls": int(unknown), "avg_latency_ms": round(float(latency))}


def totals(db: Session, scope: str, scope_id: str, project_id: str | None = None) -> dict:
    """Totals for one scope, optionally limited to a project. The agent scope includes every Sub_Agent below it."""
    if scope not in TOTAL_SCOPES:
        raise ValidationFailed(f"scope must be one of {', '.join(TOTAL_SCOPES)}", field="scope")
    if scope == "agent":
        match = UsageLedger.agent_lineage.contains(f",{scope_id},", autoescape=True)
    else:
        match = getattr(UsageLedger, f"{scope}_id") == scope_id
    stmt = select(*_aggregate_columns()).where(match)
    if project_id:
        stmt = stmt.where(UsageLedger.project_id == project_id)
    values = db.execute(stmt).one()
    return {"scope": scope, "scope_id": scope_id, **_aggregate_view(tuple(values))}


def summary(db: Session, group_by: str, project_id: str, since: datetime | None = None,
            until: datetime | None = None) -> list[dict]:
    """Usage per `group_by` value inside one project and an optional time range."""
    column = GROUP_COLUMNS.get(group_by)
    if column is None:
        raise ValidationFailed(f"group_by must be one of {', '.join(GROUP_COLUMNS)}", field="group_by")
    stmt = select(column, *_aggregate_columns()).where(UsageLedger.project_id == project_id)
    if since is not None:
        stmt = stmt.where(UsageLedger.created_at >= since)
    if until is not None:
        stmt = stmt.where(UsageLedger.created_at < until)
    rows = db.execute(stmt.group_by(column).order_by(column)).all()
    return [{"key": row[0], **_aggregate_view(tuple(row[1:]))} for row in rows]

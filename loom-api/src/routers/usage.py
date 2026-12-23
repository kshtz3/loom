"""Usage metering and budget routes.

Gateway contract (authenticate with the service API token, `Authorization: Bearer <LOOM_API_TOKEN>`):

1. Before each model call, `POST /api/usage/check` with the project, Mission, credential and Attempt
   of the call. When `allowed` is false the gateway must not start the call.
2. After the call, `POST /api/usage` with tokens, latency, provider, model and attribution. Send a
   stable `call_id` so a retry is recorded once. Cost is computed here from the Model_Registry price;
   an unknown price stores an unknown cost, never zero.
"""
from datetime import datetime

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from lib.db import get_db
from metering import budgets, ledger
from metering.ledger import CallUsage

router = APIRouter(tags=["usage"])


class UsageIn(BaseModel):
    project_id: str = Field(min_length=1, max_length=64)
    provider: str = Field(default="", max_length=40)
    model: str = Field(default="", max_length=200)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    latency_ms: int = Field(default=0, ge=0)
    credential_id: str | None = Field(default=None, max_length=64)
    task_id: str | None = Field(default=None, max_length=32)
    mission_id: str | None = Field(default=None, max_length=32)
    attempt_id: str | None = Field(default=None, max_length=32)
    agent_id: str | None = Field(default=None, max_length=64)
    parent_agent_ids: list[str] = Field(default_factory=list, max_length=8)
    call_id: str | None = Field(default=None, max_length=64)


class CheckIn(BaseModel):
    project_id: str = Field(min_length=1, max_length=64)
    mission_id: str | None = Field(default=None, max_length=32)
    credential_id: str | None = Field(default=None, max_length=64)
    attempt_id: str | None = Field(default=None, max_length=32)


class BudgetIn(BaseModel):
    limit_cents: int | None = Field(default=None, ge=0)
    warn_percent: int | None = Field(default=None, ge=1, le=100)
    project_id: str | None = Field(default=None, max_length=64)


@router.post("/api/usage", status_code=201, response_model=dict,
             summary="Record one model call (tokens, latency, cost) and accrue budgets")
def record_usage(body: UsageIn, db: Session = Depends(get_db)) -> dict:
    return ledger.record_call(db, CallUsage(**body.model_dump()))


@router.post("/api/usage/check", response_model=dict,
             summary="Check whether a new model call may start under every budget")
def check_usage(body: CheckIn, db: Session = Depends(get_db)) -> dict:
    decision = budgets.check_call(db, **body.model_dump())
    if decision.allowed and body.credential_id:
        cell_allowed, dimension = budgets.reserve_cell_for_credential(
            db, body.project_id, body.credential_id
        )
        if not cell_allowed:
            return {
                "allowed": False,
                "blocked_by": {"scope": "cell", "scope_id": dimension or "rpm"},
                "scopes": decision.scopes,
            }
    return {"allowed": decision.allowed, "blocked_by": decision.blocked_by, "scopes": decision.scopes}


@router.get("/api/usage/totals", response_model=dict,
            summary="Totals for a project, task, mission, attempt, credential or agent with sub-agents")
def usage_totals(project_id: str, scope: str, scope_id: str, db: Session = Depends(get_db)) -> dict:
    return ledger.totals(db, scope, scope_id, project_id)


@router.get("/api/usage/summary", response_model=list[dict],
            summary="Usage grouped by project, agent, model, credential, task, mission or provider")
def usage_summary(project_id: str, group_by: str = "model", since: datetime | None = None,
                  until: datetime | None = None, db: Session = Depends(get_db)) -> list[dict]:
    return ledger.summary(db, group_by, project_id, since, until)


@router.get("/api/budgets/{scope}/{scope_id}", response_model=dict,
            summary="Limit, spend and alert state of one budget scope")
def get_budget(scope: str, scope_id: str, project_id: str | None = None,
               db: Session = Depends(get_db)) -> dict:
    budgets.validate_scope(db, scope, scope_id, project_id)
    return budgets.scope_status(db, scope, scope_id)


@router.put("/api/budgets/{scope}/{scope_id}", response_model=dict,
            summary="Set or clear a budget limit and warning threshold")
def put_budget(scope: str, scope_id: str, body: BudgetIn, request: Request,
               db: Session = Depends(get_db)) -> dict:
    return budgets.set_budget(db, scope, scope_id, limit_cents=body.limit_cents,
                              warn_percent=body.warn_percent, project_id=body.project_id,
                              actor=getattr(request.state, "user_id", None))

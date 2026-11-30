"""Approvals and the editable risk table. Deciding and editing need the admin role (see rbac policy)."""
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from approvals import risk
from approvals import service as approvals
from lib.db import get_db
from rbac import accounts

router = APIRouter(prefix="/api", tags=["approvals"])


class DecisionIn(BaseModel):
    decision: Literal["grant", "deny"]
    reason: str = Field(default="", max_length=approvals.MAX_REASON)


class RiskClassIn(BaseModel):
    risk_class: Literal["low", "medium", "high"]
    description: str | None = Field(default=None, max_length=240)


def _actor(request: Request) -> str:
    return request.state.principal.user_id


@router.get("/approvals", summary="List approvals, newest first")
def list_approvals(request: Request, project_id: str | None = None, status: str | None = None,
                   db: Session = Depends(get_db)) -> list[dict]:
    allowed = accounts.visible_project_ids(db, request.state.principal)
    return approvals.list_approvals(db, project_id, status, allowed)


@router.get("/approvals/{approval_id}", summary="Read one approval")
def get_approval(approval_id: str, db: Session = Depends(get_db)) -> dict:
    return approvals.approval_json(approvals.get(db, approval_id))


@router.post("/approvals/{approval_id}/decide", summary="Grant or deny a pending approval")
def decide(approval_id: str, body: DecisionIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return approvals.decide(db, approval_id, body.decision, _actor(request), body.reason)


@router.get("/risk-classes", summary="The risk classification table")
def list_risk_classes(db: Session = Depends(get_db)) -> list[dict]:
    return risk.list_all(db)


@router.put("/risk-classes/{operation}", summary="Set the risk class of an operation")
def set_risk_class(operation: str, body: RiskClassIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return risk.set_class(db, operation, body.risk_class, body.description, _actor(request))

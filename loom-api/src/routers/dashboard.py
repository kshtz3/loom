"""Command Center dashboard: one aggregated payload for the global view."""
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from lib.db import get_db
from rbac import accounts
from services import dashboard

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=dict, summary="Aggregated Command Center payload for the caller's projects")
def dashboard_summary(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    allowed = accounts.visible_project_ids(db, request.state.principal)
    return dashboard.summary(db, allowed)

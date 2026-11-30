"""Missions: Orchestrator-planned goals for a project."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.schemas import MissionIn
from orchestrator import missions
from rbac import accounts

router = APIRouter(prefix="/api/missions", tags=["missions"])


@router.get("")
def list_missions(request: Request, project_id: str | None = None, db: Session = Depends(get_db)) -> list[dict]:
    return missions.list_missions(db, project_id, accounts.visible_project_ids(db, request.state.principal))


@router.post("")
def submit_mission(body: MissionIn, db: Session = Depends(get_db)) -> dict:
    return missions.submit(db, body)


@router.get("/{mission_id}")
def mission_detail(mission_id: str, db: Session = Depends(get_db)) -> dict:
    return missions.detail(db, mission_id)


@router.post("/{mission_id}/cancel")
def cancel_mission(mission_id: str, db: Session = Depends(get_db)) -> dict:
    return missions.cancel(db, mission_id)

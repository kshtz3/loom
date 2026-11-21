"""Missions: Orchestrator-planned goals for a project."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from conductor.lib.db import get_db
from conductor.lib.schemas import MissionIn
from conductor.orchestrator import missions

router = APIRouter(prefix="/api/missions", tags=["missions"])


@router.get("")
def list_missions(project_id: str | None = None, db: Session = Depends(get_db)) -> list[dict]:
    return missions.list_missions(db, project_id)


@router.post("")
def submit_mission(body: MissionIn, db: Session = Depends(get_db)) -> dict:
    return missions.submit(db, body)


@router.get("/{mission_id}")
def mission_detail(mission_id: str, db: Session = Depends(get_db)) -> dict:
    return missions.detail(db, mission_id)


@router.post("/{mission_id}/cancel")
def cancel_mission(mission_id: str, db: Session = Depends(get_db)) -> dict:
    return missions.cancel(db, mission_id)

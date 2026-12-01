"""Missions: Orchestrator-planned goals for a project."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.schemas import MissionIn
from orchestrator import loop_engine, missions
from rbac import accounts

router = APIRouter(prefix="/api/missions", tags=["missions"])


@router.get("", summary="List missions visible to the caller")
def list_missions(request: Request, project_id: str | None = None, db: Session = Depends(get_db)) -> list[dict]:
    return missions.list_missions(db, project_id, accounts.visible_project_ids(db, request.state.principal))


@router.post("", summary="Submit a new mission")
def submit_mission(body: MissionIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return missions.submit(db, body, request.state.principal.user_id)


@router.get("/{mission_id}/plan-versions", summary="Plan iterations of a mission, oldest first")
def mission_plan_versions(mission_id: str, db: Session = Depends(get_db)) -> list[dict]:
    return missions.plan_versions(db, mission_id)


@router.get("/{mission_id}/roster", summary="Specialist role allocations and assigned agents of a mission")
def mission_roster(mission_id: str, db: Session = Depends(get_db)) -> dict:
    return missions.roster(db, mission_id)


@router.get("/{mission_id}/loop", summary="Autonomous loop state and phase checkpoints for the mission's project")
def mission_loop(mission_id: str, loop_id: str | None = None, db: Session = Depends(get_db)) -> dict:
    mission = missions.get(db, mission_id)
    return {**loop_engine.loop_view(db, mission.project_id, loop_id), "mission_id": mission.id}
@router.get("/{mission_id}", summary="Get mission details")
def mission_detail(mission_id: str, db: Session = Depends(get_db)) -> dict:
    return missions.detail(db, mission_id)


@router.post("/{mission_id}/cancel", summary="Cancel a mission")
def cancel_mission(mission_id: str, db: Session = Depends(get_db)) -> dict:
    return missions.cancel(db, mission_id)

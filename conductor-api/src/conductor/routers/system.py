"""Health, metadata, system status and emergency stop."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from conductor.config import settings
from conductor.lib.db import get_db
from conductor.lib.timeutil import utcnow
from conductor.scheduler import engine
from conductor.services import system

router = APIRouter(tags=["system"])


class StopIn(BaseModel):
    active: bool


@router.get("/health")
def health() -> dict:
    return {"status": "ok", "version": settings.version, "time": utcnow().isoformat()}


@router.get("/api/meta")
def meta() -> dict:
    return {"name": "Conductor", "version": settings.version}


@router.get("/api/system/status")
def status(db: Session = Depends(get_db)) -> dict:
    return system.status(db, engine.last_tick_age())


@router.post("/api/system/emergency-stop")
def emergency_stop(body: StopIn, db: Session = Depends(get_db)) -> dict:
    return system.set_emergency_stop(db, body.active)

"""Health, metadata and system status."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from config import settings
from lib.db import get_db
from lib.timeutil import utcnow
from scheduler import engine
from services import system

router = APIRouter(tags=["system"])


@router.get("/health", summary="Health check")
def health() -> dict:
    return {"status": "ok", "version": settings.version, "time": utcnow().isoformat()}


@router.get("/api/meta", summary="Get Loom API metadata")
def meta() -> dict:
    return {"name": "Loom", "version": settings.version}


@router.get("/api/system/status", summary="Get system and database status")
def status(db: Session = Depends(get_db)) -> dict:
    return system.status(db, engine.last_tick_age())

"""Scheduler jobs, messages, events and settings."""
import json
from typing import Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from conductor.lib.db import get_db
from conductor.lib.exceptions import NotFoundError
from conductor.lib.schemas import JobPatch, MessageIn
from conductor.lib.serialize import job_json
from conductor.models import Event, Job
from conductor.scheduler import engine
from conductor.services import events, messages, settings_store

router = APIRouter(prefix="/api", tags=["operations"])


@router.get("/scheduler/jobs")
def jobs(db: Session = Depends(get_db)) -> dict:
    rows = [job_json(j) for j in db.scalars(select(Job).order_by(Job.name))]
    return {"jobs": rows, "last_tick_age_seconds": engine.last_tick_age()}


@router.patch("/scheduler/jobs/{name}")
def update_job(name: str, body: JobPatch, db: Session = Depends(get_db)) -> dict:
    row = db.get(Job, name)
    if row is None:
        raise NotFoundError(f"job {name} not found")
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(row, key, value)
    events.record(db, "job.updated", f"Job {name} updated", actor="operator", data=body.model_dump(exclude_none=True))
    db.commit()
    return job_json(row)


@router.post("/scheduler/jobs/{name}/run")
def run_job(name: str) -> dict:
    engine.run_now(name)
    return {"queued": name}


@router.get("/messages")
def list_messages(recipient: str | None = None, project_id: str | None = None, status: str | None = None,
                  limit: int = 200, db: Session = Depends(get_db)) -> list[dict]:
    return messages.list_messages(db, recipient, project_id, status, limit)


@router.post("/messages")
def send_message(body: MessageIn, db: Session = Depends(get_db)) -> dict:
    return messages.send(db, body)


@router.post("/messages/{message_id}/ack")
def ack(message_id: int, db: Session = Depends(get_db)) -> dict:
    return messages.acknowledge(db, message_id)


def _event_query(after: int, project_id: str | None, kind: str | None, q: str | None, limit: int) -> Any:
    query = select(Event).where(Event.id > after).order_by(Event.id.desc()).limit(min(limit, 2000))
    if project_id:
        query = query.where(Event.project_id == project_id)
    if kind:
        query = query.where(Event.kind.startswith(kind))
    if q:
        query = query.where(Event.summary.ilike(f"%{q}%"))
    return query


@router.get("/events")
def list_events(after: int = 0, project_id: str | None = None, kind: str | None = None, q: str | None = None,
                limit: int = 200, db: Session = Depends(get_db)) -> list[dict]:
    return [events.event_json(e) for e in db.scalars(_event_query(after, project_id, kind, q, limit))]


@router.get("/events/export")
def export_events(project_id: str | None = None, kind: str | None = None, q: str | None = None,
                  db: Session = Depends(get_db)) -> Response:
    rows = [events.event_json(e) for e in db.scalars(_event_query(0, project_id, kind, q, 2000))]
    return Response(json.dumps(rows, indent=2), media_type="application/json",
                    headers={"Content-Disposition": "attachment; filename=conductor-events.json"})


@router.get("/settings")
def get_settings(db: Session = Depends(get_db)) -> dict:
    return {"values": settings_store.get_all(db), "ranges": settings_store.RANGES}


@router.patch("/settings")
def patch_settings(changes: dict[str, Any] = Body(...), db: Session = Depends(get_db)) -> dict:
    return {"values": settings_store.update(db, changes), "ranges": settings_store.RANGES}

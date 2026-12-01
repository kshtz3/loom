"""Scheduler jobs, messages, events and settings."""
import json
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.exceptions import NotFoundError
from lib.schemas import JobPatch, MessageIn
from services.serialize import job_json
from models.comms import Event
from models.system import Job
from rbac import accounts
from scheduler import engine, throttle
from scheduler.throttle import SwarmTopologyOut, WorkspaceThrottleCap, WorkspaceThrottleIn
from services import events, messages, settings_store

router = APIRouter(prefix="/api", tags=["operations"])


@router.get("/scheduler/jobs", summary="List scheduler jobs and last tick age")
def jobs(db: Session = Depends(get_db)) -> dict:
    rows = [job_json(j) for j in db.scalars(select(Job).order_by(Job.name))]
    return {"jobs": rows, "last_tick_age_seconds": engine.last_tick_age()}


@router.patch("/scheduler/jobs/{name}", summary="Update a scheduler job configuration")
def update_job(name: str, body: JobPatch, db: Session = Depends(get_db)) -> dict:
    row = db.get(Job, name)
    if row is None:
        raise NotFoundError(f"job {name} not found")
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(row, key, value)
    events.record(db, "job.updated", f"Job {name} updated", actor="operator", data=body.model_dump(exclude_none=True))
    db.commit()
    return job_json(row)


@router.post("/scheduler/jobs/{name}/run", summary="Trigger a scheduler job immediately")
def run_job(name: str) -> dict:
    engine.run_now(name)
    return {"queued": name}


@router.get("/messages", summary="List agent messages")
def list_messages(request: Request, recipient: str | None = None, project_id: str | None = None, status: str | None = None,
                  limit: int = 200, db: Session = Depends(get_db)) -> list[dict]:
    return messages.list_messages(db, recipient, project_id, status, limit,
                                  accounts.visible_project_ids(db, request.state.principal))


@router.post("/messages", summary="Send a message to an agent")
def send_message(body: MessageIn, db: Session = Depends(get_db)) -> dict:
    return messages.send(db, body)


@router.post("/messages/{message_id}/ack", summary="Acknowledge an agent message")
def ack(message_id: int, db: Session = Depends(get_db)) -> dict:
    return messages.acknowledge(db, message_id)


def _event_query(after: int, project_id: str | None, kind: str | None, q: str | None, limit: int,
                 allowed: set[str] | None = None) -> Any:
    query = select(Event).where(Event.id > after).order_by(Event.id.desc()).limit(min(limit, 2000))
    query = accounts.restrict(query, Event.project_id, allowed, include_global=True)
    if project_id:
        query = query.where(Event.project_id == project_id)
    if kind:
        query = query.where(Event.kind.startswith(kind))
    if q:
        query = query.where(Event.summary.ilike(f"%{q}%"))
    return query


@router.get("/events", summary="List platform events")
def list_events(request: Request, after: int = 0, project_id: str | None = None, kind: str | None = None, q: str | None = None,
                limit: int = 200, db: Session = Depends(get_db)) -> list[dict]:
    return [events.event_json(e) for e in db.scalars(_event_query(
        after, project_id, kind, q, limit, accounts.visible_project_ids(db, request.state.principal)))]


@router.get(
    "/events/export",
    summary="Export platform events as JSON",
    responses={200: {"description": "Exported events JSON file", "content": {"application/json": {}}}},
)
def export_events(request: Request, project_id: str | None = None, kind: str | None = None, q: str | None = None,
                  db: Session = Depends(get_db)) -> Response:
    rows = [events.event_json(e) for e in db.scalars(_event_query(
        0, project_id, kind, q, 2000, accounts.visible_project_ids(db, request.state.principal)))]
    return Response(json.dumps(rows, indent=2), media_type="application/json",
                    headers={"Content-Disposition": "attachment; filename=loom-events.json"})


@router.get("/settings", summary="Get platform settings and allowed ranges")
def get_settings(db: Session = Depends(get_db)) -> dict:
    return {"values": settings_store.get_all(db), "ranges": settings_store.RANGES}


@router.patch("/settings", summary="Update platform settings")
def patch_settings(changes: dict[str, Any] = Body(...), db: Session = Depends(get_db)) -> dict:
    return {"values": settings_store.update(db, changes), "ranges": settings_store.RANGES}


@router.get(
    "/swarms/topology",
    summary="Build live Swarm topology graph and per-workspace quota status",
    response_model=SwarmTopologyOut,
)
def get_swarm_topology(
    request: Request,
    project_id: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    allowed = accounts.visible_project_ids(db, request.state.principal)
    return throttle.build_swarm_topology(db, project_id=project_id, allowed_projects=allowed)


@router.post(
    "/swarms/throttle",
    summary="Update per-workspace resource and token throttle caps",
    response_model=WorkspaceThrottleCap,
)
def set_swarm_throttle(
    body: WorkspaceThrottleIn,
    request: Request,
    db: Session = Depends(get_db),
) -> WorkspaceThrottleCap:
    actor = getattr(request.state, "user_id", None) or "operator"
    return throttle.set_workspace_cap(db, body, actor=actor)

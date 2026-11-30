"""Event recording and live fan-out.

Events are persisted with incremental ids and published to the Valkey event bus
only after the surrounding transaction commits, from any thread.
"""
import logging
import uuid
from typing import Any

from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session

from config import settings
from lib.db import SessionLocal
from lib.timeutil import iso, utcnow
from models.comms import Event
from services.event_bus import EventBus

logger = logging.getLogger(__name__)
_PENDING = "loom_pending_events"

bus = EventBus(settings.valkey_url)


def _queue(db: Session, payload: dict[str, Any]) -> None:
    db.info.setdefault(_PENDING, []).append(payload)


def record(db: Session, kind: str, summary: str, *, actor: str = "system",
           project_id: str | None = None, data: dict[str, Any] | None = None) -> Event:
    """Persist an audit event and queue it for broadcast after commit."""
    row = Event(kind=kind, summary=summary[:500], actor=actor, project_id=project_id,
                data=data or {}, ts=utcnow())
    db.add(row)
    db.flush()
    _queue(db, {"type": "event", "event": event_json(row)})
    return row


def signal(db: Session, kind: str, data: dict[str, Any]) -> None:
    """Queue a transient (non-audited) update, such as a state refresh hint."""
    _queue(db, {"type": "signal", "kind": kind, "data": data})


def event_json(row: Event) -> dict[str, Any]:
    return {"id": row.id, "ts": iso(row.ts), "kind": row.kind, "actor": row.actor,
            "project_id": row.project_id, "summary": row.summary, "data": row.data or {}}


def envelope(payload: dict[str, Any]) -> dict[str, Any]:
    """Wrap a console message in the bus envelope. The message itself travels as `payload`."""
    if payload.get("type") == "event":
        row = payload["event"]
        return {"event_id": str(row["id"]), "project_id": row["project_id"], "type": row["kind"],
                "payload": payload, "occurred_at": row["ts"]}
    data = payload.get("data") or {}
    return {"event_id": uuid.uuid4().hex, "project_id": data.get("project_id"),
            "type": payload.get("kind", "signal"), "payload": payload, "occurred_at": iso(utcnow())}


@sa_event.listens_for(SessionLocal, "after_commit")
def _publish_after_commit(session: Session) -> None:
    for payload in session.info.pop(_PENDING, []):
        bus.publish(envelope(payload))


@sa_event.listens_for(SessionLocal, "after_rollback")
def _discard_after_rollback(session: Session) -> None:
    session.info.pop(_PENDING, None)

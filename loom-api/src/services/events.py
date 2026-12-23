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
from services.event_bus import EventBus, STREAM_TYPES, classify_stream

logger = logging.getLogger(__name__)
_PENDING = "loom_pending_events"

bus = EventBus(settings.valkey_url)


def _queue(db: Session, payload: dict[str, Any]) -> None:
    db.info.setdefault(_PENDING, []).append(payload)


def record(db: Session, kind: str, summary: str, *, actor: str = "system",
           project_id: str | None = None, data: dict[str, Any] | None = None,
           stream: str | None = None) -> Event:
    """Persist an audit event and queue it for broadcast after commit."""
    row = Event(kind=kind, summary=summary[:500], actor=actor, project_id=project_id,
                data=data or {}, ts=utcnow())
    db.add(row)
    db.flush()
    queued: dict[str, Any] = {"type": "event", "event": event_json(row)}
    if stream is not None:
        if stream not in STREAM_TYPES:
            raise ValueError(f"unsupported stream type: {stream}")
        queued["stream"] = stream
    _queue(db, queued)
    return row


def signal(db: Session, kind: str, data: dict[str, Any], *, stream: str | None = None) -> None:
    """Queue a transient (non-audited) update, such as a state refresh hint."""
    queued: dict[str, Any] = {"type": "signal", "kind": kind, "data": data}
    if stream is not None:
        if stream not in STREAM_TYPES:
            raise ValueError(f"unsupported stream type: {stream}")
        queued["stream"] = stream
    _queue(db, queued)


def emit(db: Session, stream: str, data: dict[str, Any], *,
         event_type: str | None = None, project_id: str | None = None) -> None:
    """Queue a typed multiplexed SSE signal envelope on one of STREAM_TYPES."""
    if stream not in STREAM_TYPES:
        raise ValueError(f"unsupported stream type: {stream}")
    body = dict(data)
    if project_id is not None and "project_id" not in body:
        body["project_id"] = project_id
    signal(db, event_type or stream, body, stream=stream)


def event_json(row: Event) -> dict[str, Any]:
    return {"id": row.id, "ts": iso(row.ts), "kind": row.kind, "actor": row.actor,
            "project_id": row.project_id, "summary": row.summary, "data": row.data or {}}


def envelope(payload: dict[str, Any]) -> dict[str, Any]:
    """Wrap a console message in the bus envelope. The message itself travels as `payload`."""
    if payload.get("type") == "event":
        row = payload["event"]
        event_type = str(row["kind"])
        stream = str(payload.get("stream") or classify_stream(event_type))
        return {"event_id": str(row["id"]), "project_id": row["project_id"], "type": event_type,
                "stream": stream, "payload": payload, "occurred_at": row["ts"]}
    data = payload.get("data") or {}
    event_type = str(payload.get("kind", "signal"))
    stream = str(payload.get("stream") or classify_stream(event_type))
    return {"event_id": uuid.uuid4().hex, "project_id": data.get("project_id"),
            "type": event_type, "stream": stream, "payload": payload, "occurred_at": iso(utcnow())}


@sa_event.listens_for(SessionLocal, "after_commit")
def _publish_after_commit(session: Session) -> None:
    for payload in session.info.pop(_PENDING, []):
        bus.publish(envelope(payload))


@sa_event.listens_for(SessionLocal, "after_rollback")
def _discard_after_rollback(session: Session) -> None:
    session.info.pop(_PENDING, None)

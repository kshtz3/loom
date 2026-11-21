"""Event recording and live fan-out.

Events are persisted with incremental ids and published to WebSocket subscribers
only after the surrounding transaction commits, from any thread.
"""
import asyncio
import logging
from typing import Any

from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session

from conductor.lib.db import SessionLocal
from conductor.lib.timeutil import iso, utcnow
from conductor.models import Event

logger = logging.getLogger(__name__)
_PENDING = "conductor_pending_events"


class EventHub:
    """Thread-safe broadcaster to asyncio queues owned by WebSocket handlers."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queues: set[asyncio.Queue[dict[str, Any]]] = set()

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1000)
        self._queues.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._queues.discard(queue)

    @property
    def subscribers(self) -> int:
        return len(self._queues)

    def _fanout(self, payload: dict[str, Any]) -> None:
        for queue in list(self._queues):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                logger.warning("dropping event for slow subscriber")

    def publish(self, payload: dict[str, Any]) -> None:
        if self._loop is None or self._loop.is_closed():
            return
        self._loop.call_soon_threadsafe(self._fanout, payload)


hub = EventHub()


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


@sa_event.listens_for(SessionLocal, "after_commit")
def _publish_after_commit(session: Session) -> None:
    for payload in session.info.pop(_PENDING, []):
        hub.publish(payload)


@sa_event.listens_for(SessionLocal, "after_rollback")
def _discard_after_rollback(session: Session) -> None:
    session.info.pop(_PENDING, None)

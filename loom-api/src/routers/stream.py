"""Live event streams fed by the Valkey event bus: Server-Sent Events and the console WebSocket."""
import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Header, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from lib.db import session_scope
from lib.exceptions import AuthorizationError
from models.comms import Event
from rbac import accounts
from rbac.middleware import session_principal
from rbac.policy import PRIVILEGED_ROLES
from rbac.sessions import Principal
from services import durable_engine, events
from services.event_bus import EventBus, visible

router = APIRouter()
logger = logging.getLogger(__name__)
REPLAY_LIMIT = 500
KEEPALIVE_SECONDS = 25


def _replay(after: int, projects: set[str] | None = None) -> list[dict]:
    with session_scope() as db:
        query = select(Event).where(Event.id > after).order_by(Event.id).limit(REPLAY_LIMIT)
        rows = [events.event_json(e) for e in db.scalars(query)]
    return [row for row in rows if visible(row, projects)]


def _replay_mission(after_seq: int, projects: set[str] | None = None,
                    run_id: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as db:
        return durable_engine.replay_mission_events(db, after_seq, projects, run_id, REPLAY_LIMIT)


def sse_frame(envelope: dict[str, Any]) -> str:
    """Format one envelope as a Server-Sent Events frame."""
    lines = []
    payload = envelope.get("payload") or {}
    if payload.get("type") == "event":
        lines.append(f"id: {envelope['event_id']}")
    lines.append(f"event: {envelope.get('type', 'message')}")
    lines.append(f"data: {json.dumps(envelope)}")
    return "\n".join(lines) + "\n\n"


def _replay_envelope(row: dict[str, Any]) -> dict[str, Any]:
    return events.envelope({"type": "event", "event": row})


async def sse_stream(bus: EventBus, projects: set[str] | None, after: int = 0,
                     keepalive: float = KEEPALIVE_SECONDS,
                     mission_after: int | None = None,
                     run_id: str | None = None) -> AsyncIterator[str]:
    """Yield SSE frames for envelopes visible to `projects`, after replaying missed events."""
    queue = bus.subscribe()
    try:
        yield ": connected\n\n"
        if after:
            for row in await asyncio.to_thread(_replay, after, projects):
                yield sse_frame(_replay_envelope(row))
        if mission_after is not None:
            for item in await asyncio.to_thread(_replay_mission, mission_after, projects, run_id):
                yield sse_frame(item)
        while True:
            try:
                envelope = await asyncio.wait_for(queue.get(), timeout=keepalive)
            except asyncio.TimeoutError:
                yield ": ping\n\n"
                continue
            if visible(envelope, projects):
                yield sse_frame(envelope)
    finally:
        bus.unsubscribe(queue)


def _visible_projects(principal: Principal | None, requested: list[str] | None) -> set[str] | None:
    """Projects a client may watch. None means every project.

    Admins, owners and service callers may watch any project they ask for. Other users are
    limited to the projects they belong to, and a request for others is silently narrowed.
    """
    wanted = set(requested) if requested else None
    if principal is None or principal.service or principal.role in PRIVILEGED_ROLES:
        return wanted
    with session_scope() as db:
        member = accounts.member_project_ids(db, principal.user_id)
    return member if wanted is None else member & wanted


def _numeric_id(value: str | None) -> int | None:
    return int(value) if value and value.isdigit() else None


def _last_id(value: str | None) -> int:
    return _numeric_id(value) or 0


@router.get(
    "/api/v1/events",
    tags=["events"],
    summary="Server-Sent Events scoped to the caller's projects",
    responses={200: {"description": "SSE event stream", "content": {"text/event-stream": {}}}},
)
async def stream_events(
    request: Request,
    project_id: list[str] | None = Query(default=None),
    run_id: str | None = Query(default=None),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    """Stream platform events plus events of the caller's projects, authenticated via Authorization: Bearer."""
    principal: Principal | None = getattr(request.state, "principal", None)
    if principal is None:
        raise AuthorizationError("missing bearer authentication for event stream")
    scope = await asyncio.to_thread(_visible_projects, principal, project_id)
    parsed_id = _numeric_id(last_event_id)
    run_scope = run_id if isinstance(run_id, str) and run_id else None
    body = sse_stream(events.bus, scope, parsed_id or 0, mission_after=parsed_id, run_id=run_scope)
    return StreamingResponse(
        body,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )



@router.websocket("/ws/events")
async def event_stream(ws: WebSocket) -> None:
    await ws.accept()
    try:
        hello = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=10))
    except (asyncio.TimeoutError, json.JSONDecodeError, WebSocketDisconnect):
        await ws.close(code=4400)
        return
    if not isinstance(hello, dict):
        await ws.close(code=4400)
        return
    principal = await asyncio.to_thread(session_principal, hello.get("token"))
    if principal is None:
        await ws.send_json({"type": "error", "detail": "unauthorized"})
        await ws.close(code=4401)
        return
    scope = await asyncio.to_thread(_visible_projects, principal, None)
    queue = events.bus.subscribe()
    try:
        backlog = await asyncio.to_thread(_replay, _last_id(str(hello.get("after") or "")), scope)
        await ws.send_json({"type": "hello", "replayed": len(backlog)})
        for item in backlog:
            await ws.send_json({"type": "event", "event": item})
        while True:
            try:
                envelope = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_SECONDS)
            except asyncio.TimeoutError:
                await ws.send_json({"type": "ping"})
                continue
            if visible(envelope, scope):
                await ws.send_json(envelope["payload"])
    except (WebSocketDisconnect, RuntimeError):
        logger.debug("websocket closed")
    finally:
        events.bus.unsubscribe(queue)

"""Live event streams fed by the Valkey event bus: Server-Sent Events and the console WebSocket."""
import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Header, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from lib.db import session_scope
from lib.exceptions import ValidationFailed
from models.comms import Event
from rbac import accounts, policy, sessions
from rbac.middleware import session_principal
from rbac.policy import PRIVILEGED_ROLES
from rbac.sessions import Principal
from services import events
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
                     keepalive: float = KEEPALIVE_SECONDS) -> AsyncIterator[str]:
    """Yield SSE frames for envelopes visible to `projects`, after replaying missed events."""
    queue = bus.subscribe()
    try:
        yield ": connected\n\n"
        if after:
            for row in await asyncio.to_thread(_replay, after, projects):
                yield sse_frame(_replay_envelope(row))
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


def _last_id(value: str | None) -> int:
    return int(value) if value and value.isdigit() else 0


@router.get("/api/v1/events", tags=["events"], summary="Server-Sent Events scoped to the caller's projects")
async def stream_events(request: Request, project_id: list[str] | None = Query(default=None),
                        last_event_id: str | None = Header(default=None)) -> StreamingResponse:
    """Stream platform events plus events of the caller's projects, optionally narrowed by `project_id`."""
    scope = await asyncio.to_thread(_visible_projects, request.state.principal, project_id)
    body = sse_stream(events.bus, scope, _last_id(last_event_id))
    return StreamingResponse(body, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/api/v1/events/auth", status_code=204, tags=["events"],
             summary="Set the short-lived stream cookie used by EventSource")
def stream_cookie(request: Request) -> Response:
    """Browsers cannot attach headers to EventSource, so this sets an HttpOnly cookie for the stream path.

    The cookie holds a stream-only token that expires in 15 minutes and is sent to the stream path
    alone. It never appears in a URL, so access logs do not record it.
    """
    principal: Principal = request.state.principal
    if principal.service:
        raise ValidationFailed("service tokens stream with their header and need no cookie")
    response = Response(status_code=204)
    response.set_cookie(policy.STREAM_COOKIE, sessions.issue_stream_token(principal),
                        max_age=sessions.STREAM_TOKEN_SECONDS, path=policy.STREAM_PATH, httponly=True,
                        samesite="strict", secure=request.url.scheme == "https")
    return response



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

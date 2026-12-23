"""Live event streams fed by the Valkey event bus: Server-Sent Events and the console WebSocket."""
import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Header, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from lib.db import session_scope
from lib.exceptions import AuthorizationError
from models.comms import Event
from models.durable import MissionRun
from models.run import Run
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
CLEAN_RUN_STATUSES = frozenset({"completed", "succeeded", "done"})
CLEAN_RUN_EVENT_TYPES = frozenset({
    "done",
    "run.done",
    "run.completed",
    "mission.completed",
    "mission_run.completed",
    "run.finished",
})


def _replay(after: int, projects: set[str] | None = None) -> list[dict]:
    with session_scope() as db:
        query = select(Event).where(Event.id > after).order_by(Event.id).limit(REPLAY_LIMIT)
        rows = [events.event_json(e) for e in db.scalars(query)]
    return [row for row in rows if visible(row, projects)]


def _replay_mission(after_seq: int, projects: set[str] | None = None,
                    run_id: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as db:
        return durable_engine.replay_mission_events(db, after_seq, projects, run_id, REPLAY_LIMIT)


def _query_run_done(run_id: str, projects: set[str] | None = None) -> dict[str, Any] | None:
    """Return completion metadata if the scoped run_id finished cleanly."""
    try:
        with session_scope() as db:
            mission_run = db.get(MissionRun, run_id)
            if mission_run is not None:
                if projects is not None and mission_run.project_id not in projects:
                    return None
                if mission_run.status in CLEAN_RUN_STATUSES:
                    return {"run_id": run_id, "project_id": mission_run.project_id, "status": mission_run.status}
                return None
            run_row = db.get(Run, run_id)
            if run_row is not None:
                if projects is not None and run_row.project_id not in projects:
                    return None
                if run_row.status in CLEAN_RUN_STATUSES:
                    return {"run_id": run_id, "project_id": run_row.project_id, "status": run_row.status}
    except SQLAlchemyError:
        logger.debug("run completion check skipped for %s", run_id, exc_info=True)
    return None


def sse_frame(envelope: dict[str, Any]) -> str:
    """Format one envelope as a Server-Sent Events frame."""
    lines = []
    payload = envelope.get("payload") or {}
    if payload.get("type") == "event":
        lines.append(f"id: {envelope['event_id']}")
    lines.append(f"event: {envelope.get('type', 'message')}")
    lines.append(f"data: {json.dumps(envelope)}")
    return "\n".join(lines) + "\n\n"


def _done_frame(run_id: str, detail: dict[str, Any] | None = None) -> str:
    body = {"run_id": run_id, "status": (detail or {}).get("status", "completed")}
    if detail and detail.get("project_id"):
        body["project_id"] = detail["project_id"]
    return f"event: done\ndata: {json.dumps(body)}\n\n"


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _envelope_run_id(envelope: dict[str, Any]) -> str | None:
    payload = _dict(envelope.get("payload"))
    ev = _dict(payload.get("event"))
    candidates = (
        envelope.get("run_id"),
        payload.get("run_id"),
        _dict(payload.get("data")).get("run_id"),
        ev.get("run_id"),
        _dict(ev.get("data")).get("run_id"),
    )
    for item in candidates:
        if isinstance(item, str) and item:
            return item
    return None


def _matches_run(envelope: dict[str, Any], run_id: str | None) -> bool:
    if not run_id:
        return True
    env_run_id = _envelope_run_id(envelope)
    return env_run_id is None or env_run_id == run_id


def _is_clean_run_completion(envelope: dict[str, Any], run_id: str | None) -> dict[str, Any] | None:
    if not run_id or _envelope_run_id(envelope) != run_id:
        return None
    ev_type = str(envelope.get("type") or "").strip().lower()
    if ev_type not in CLEAN_RUN_EVENT_TYPES:
        return None
    payload = _dict(envelope.get("payload"))
    data = _dict(payload.get("data"))
    ev_data = _dict(_dict(payload.get("event")).get("data"))
    status = str(data.get("status") or ev_data.get("status") or payload.get("status") or "").lower()
    exit_code = data.get("exit_code", ev_data.get("exit_code"))
    if ev_type == "run.finished" and status not in CLEAN_RUN_STATUSES and exit_code not in (None, 0):
        return None
    if status in {"failed", "cancelled", "expired", "error"}:
        return None
    return {"run_id": run_id, "project_id": envelope.get("project_id"), "status": status or "completed"}


def _replay_envelope(row: dict[str, Any]) -> dict[str, Any]:
    return events.envelope({"type": "event", "event": row})


async def _initial_replay(
    projects: set[str] | None,
    after: int,
    mission_after: int | None,
    run_id: str | None,
) -> list[str]:
    frames: list[str] = []
    if after:
        for row in await asyncio.to_thread(_replay, after, projects):
            frames.append(sse_frame(_replay_envelope(row)))
    if mission_after is not None:
        for item in await asyncio.to_thread(_replay_mission, mission_after, projects, run_id):
            frames.append(sse_frame(item))
    return frames


def _should_emit(
    envelope: dict[str, Any],
    projects: set[str] | None,
    run_id: str | None,
    streams: set[str] | None,
) -> bool:
    if not visible(envelope, projects) or not _matches_run(envelope, run_id):
        return False
    return not streams or envelope.get("stream") in streams


async def _check_done_frame(
    run_id: str | None, projects: set[str] | None, done_emitted: bool
) -> tuple[bool, str | None]:
    if not run_id or done_emitted:
        return done_emitted, None
    detail = await asyncio.to_thread(_query_run_done, run_id, projects)
    if detail is None:
        return False, None
    return True, _done_frame(run_id, detail)


async def sse_stream(bus: EventBus, projects: set[str] | None, after: int = 0,
                     keepalive: float = KEEPALIVE_SECONDS,
                     mission_after: int | None = None,
                     run_id: str | None = None,
                     streams: set[str] | None = None) -> AsyncIterator[str]:
    """Yield SSE frames for envelopes visible to `projects`, after replaying missed events."""
    queue = bus.subscribe()
    done_emitted = False
    try:
        yield ": connected\n\n"
        for frame in await _initial_replay(projects, after, mission_after, run_id):
            yield frame
        done_emitted, initial_done = await _check_done_frame(run_id, projects, done_emitted)
        if initial_done is not None:
            yield initial_done
        while True:
            try:
                envelope = await asyncio.wait_for(queue.get(), timeout=keepalive)
            except asyncio.TimeoutError:
                done_emitted, polled_done = await _check_done_frame(run_id, projects, done_emitted)
                if polled_done is not None:
                    yield polled_done
                yield ": ping\n\n"
                continue
            if not _should_emit(envelope, projects, run_id, streams):
                continue
            yield sse_frame(envelope)
            if not done_emitted:
                done_detail = _is_clean_run_completion(envelope, run_id)
                if done_detail is not None:
                    done_emitted = True
                    yield _done_frame(run_id, done_detail)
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
    stream: list[str] | None = Query(default=None),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    """Stream platform events plus events of the caller's projects, authenticated via Authorization: Bearer."""
    principal: Principal | None = getattr(request.state, "principal", None)
    if principal is None:
        raise AuthorizationError("missing bearer authentication for event stream")
    scope = await asyncio.to_thread(_visible_projects, principal, project_id)
    parsed_id = _numeric_id(last_event_id)
    run_scope = run_id if isinstance(run_id, str) and run_id else None
    stream_scope = set(stream) if isinstance(stream, list) and stream else None
    body = sse_stream(
        events.bus,
        scope,
        parsed_id or 0,
        mission_after=parsed_id,
        run_id=run_scope,
        streams=stream_scope,
    )
    return StreamingResponse(
        body,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.websocket("/ws/events")
async def event_stream(ws: WebSocket) -> None:
    """Stream live platform and project events over WebSocket."""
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

"""WebSocket event stream with resync from the last seen event id."""
import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from conductor.config import settings
from conductor.lib.auth import token_ok
from conductor.lib.db import session_scope
from conductor.models import Event
from conductor.services import events

router = APIRouter()
logger = logging.getLogger(__name__)
REPLAY_LIMIT = 500


def _replay(after: int) -> list[dict]:
    with session_scope() as db:
        query = select(Event).where(Event.id > after).order_by(Event.id).limit(REPLAY_LIMIT)
        return [events.event_json(e) for e in db.scalars(query)]


@router.websocket("/ws/events")
async def event_stream(ws: WebSocket) -> None:
    await ws.accept()
    try:
        hello = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=10))
    except (asyncio.TimeoutError, json.JSONDecodeError, WebSocketDisconnect):
        await ws.close(code=4400)
        return
    if not token_ok(hello.get("token"), settings.api_token):
        await ws.send_json({"type": "error", "detail": "unauthorized"})
        await ws.close(code=4401)
        return
    queue = events.hub.subscribe()
    try:
        backlog = await asyncio.to_thread(_replay, int(hello.get("after") or 0))
        await ws.send_json({"type": "hello", "replayed": len(backlog)})
        for item in backlog:
            await ws.send_json({"type": "event", "event": item})
        while True:
            try:
                payload = await asyncio.wait_for(queue.get(), timeout=25)
            except asyncio.TimeoutError:
                payload = {"type": "ping"}
            await ws.send_json(payload)
    except (WebSocketDisconnect, RuntimeError):
        logger.debug("websocket closed")
    finally:
        events.hub.unsubscribe(queue)

"""Event bus integration: two API instances share one Valkey and a client on A sees B's event.

Requires the Valkey service named by LOOM_VALKEY_URL (the compose `loom-redis` service).
"""
import asyncio
import json

from config import settings
from routers.stream import sse_stream
from services import events
from services.event_bus import EventBus, channel_for, visible

WAIT = 5.0


def _data_of(frame: str) -> dict:
    line = next(part for part in frame.splitlines() if part.startswith("data: "))
    return json.loads(line[len("data: "):])


async def _next_data_frame(stream) -> str:
    while True:
        frame = await asyncio.wait_for(stream.__anext__(), WAIT)
        if "data: " in frame:
            return frame


def _event_envelope(project_id: str | None, event_id: int = 7) -> dict:
    row = {"id": event_id, "ts": "2026-01-01T00:00:00Z", "kind": "task.status", "actor": "t",
           "project_id": project_id, "summary": "s", "data": {}}
    return events.envelope({"type": "event", "event": row})


async def _cross_instance(project_id: str | None, watched: set[str] | None) -> tuple[str, int]:
    instance_a, instance_b = EventBus(settings.valkey_url), EventBus(settings.valkey_url)
    await instance_a.start()
    try:
        assert await instance_a.wait_ready(WAIT)
        stream = sse_stream(instance_a, watched, keepalive=0.2)
        await stream.__anext__()
        hidden = _event_envelope("other-project", 1)
        published = [instance_b.publish(hidden), instance_b.publish(_event_envelope(project_id))]
        assert all(published)
        frame = await _next_data_frame(stream)
        await stream.aclose()
        return frame, instance_a.subscribers
    finally:
        await instance_a.stop()
        await instance_b.stop()


def test_client_on_instance_a_receives_event_published_by_instance_b():
    frame, _ = asyncio.run(_cross_instance("proj-a", {"proj-a"}))
    assert frame.startswith("id: 7\nevent: task.status\n")
    assert _data_of(frame)["project_id"] == "proj-a"


def test_platform_events_reach_a_project_scoped_client():
    frame, _ = asyncio.run(_cross_instance(None, {"proj-a"}))
    assert _data_of(frame)["project_id"] is None


def test_unsubscribed_after_stream_closes():
    _, remaining = asyncio.run(_cross_instance("proj-a", None))
    assert remaining == 0


def test_channel_names_follow_the_design():
    assert channel_for("p1") == "loom:events:p1"
    assert channel_for(None) == "loom:events:platform"


def test_visibility_scoping():
    envelope = {"project_id": "p1"}
    assert visible(envelope, None)
    assert visible(envelope, {"p1"})
    assert not visible(envelope, {"p2"})
    assert visible({"project_id": None}, {"p2"})

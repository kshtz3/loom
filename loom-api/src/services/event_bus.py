"""Valkey pub/sub event bus.

Every event is published to `loom:events:{project_id}` or `loom:events:platform`. Each API
instance holds one pattern subscription and hands received envelopes to the queues of its
own connected clients. There is no in-memory delivery path: a publisher never calls its own
subscribers directly, so all instances see an event the same way.
"""
import asyncio
import contextlib
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

import redis
import redis.asyncio as aioredis

logger = logging.getLogger(__name__)

CHANNEL_PREFIX = "loom:events:"
PLATFORM_CHANNEL = CHANNEL_PREFIX + "platform"
QUEUE_SIZE = 1000
POLL_SECONDS = 1.0
RETRY_SECONDS = 1.0
CONNECT_TIMEOUT = 2.0

STREAM_TYPES: tuple[str, ...] = (
    "mission",
    "trajectory",
    "logs",
    "chat",
    "thread",
    "approval",
    "agent_message",
    "topology_flow",
    "file_changed",
    "reasoning",
)
_STREAM_TYPE_SET = frozenset(STREAM_TYPES)
_PREFIX_TO_STREAM: tuple[tuple[str, str], ...] = (
    ("run.log", "logs"),
    ("logs.", "logs"),
    ("log.", "logs"),
    ("mission.", "mission"),
    ("loop.", "mission"),
    ("task.", "trajectory"),
    ("run.", "trajectory"),
    ("sandbox.", "trajectory"),
    ("attempt.", "trajectory"),
    ("chat.", "chat"),
    ("thread.", "thread"),
    ("agent_thread.", "thread"),
    ("approval.", "approval"),
    ("attention.", "approval"),
    ("agent_message.", "agent_message"),
    ("handoff.", "agent_message"),
    ("message.", "agent_message"),
    ("topology_flow.", "topology_flow"),
    ("topology.", "topology_flow"),
    ("orchestrator.dispatch", "topology_flow"),
    ("agent.state", "topology_flow"),
    ("agent.registered", "topology_flow"),
    ("agent.offline", "topology_flow"),
    ("file_changed.", "file_changed"),
    ("file.", "file_changed"),
    ("worktree.", "file_changed"),
    ("git.", "file_changed"),
    ("proof.", "file_changed"),
    ("reasoning.", "reasoning"),
    ("quality_gate.", "reasoning"),
    ("four_gate_verification.", "reasoning"),
    ("wiki.", "reasoning"),
)


def classify_stream(event_type: str) -> str:
    """Map an event kind or signal name onto one of the typed multiplexed SSE stream channels."""
    kind = (event_type or "").strip().lower()
    if kind in _STREAM_TYPE_SET:
        return kind
    for prefix, stream in _PREFIX_TO_STREAM:
        if kind.startswith(prefix):
            return stream
    return "trajectory"


def make_envelope(
    event_type: str,
    data: dict[str, Any],
    *,
    project_id: str | None = None,
    event_id: str | None = None,
    stream: str | None = None,
    occurred_at: str | None = None,
) -> dict[str, Any]:
    """Build a typed SSE bus envelope carrying `stream` alongside the existing payload fields."""
    resolved_stream = stream or classify_stream(event_type)
    if resolved_stream not in _STREAM_TYPE_SET:
        raise ValueError(f"unsupported stream type: {resolved_stream}")
    return {
        "event_id": event_id or uuid.uuid4().hex,
        "project_id": project_id,
        "type": event_type,
        "stream": resolved_stream,
        "payload": data,
        "occurred_at": occurred_at or datetime.now(timezone.utc).isoformat(),
    }


def channel_for(project_id: str | None) -> str:
    """Return the channel that carries events of one project, or the platform channel."""
    return CHANNEL_PREFIX + project_id if project_id else PLATFORM_CHANNEL


def visible(envelope: dict[str, Any], projects: set[str] | None) -> bool:
    """True when a client scoped to `projects` (None means every project) may see the envelope."""
    project_id = envelope.get("project_id")
    return projects is None or not project_id or project_id in projects


class EventBus:
    """Publishes envelopes to Valkey and fans received envelopes out to local queues."""

    def __init__(self, url: str) -> None:
        self._url = url
        self._publisher: redis.Redis | None = None
        self._queues: set[asyncio.Queue[dict[str, Any]]] = set()
        self._task: asyncio.Task[None] | None = None
        self._ready = asyncio.Event()

    def publish(self, envelope: dict[str, Any]) -> bool:
        """Publish from any thread. Returns False when Valkey is unreachable."""
        if self._publisher is None:
            self._publisher = redis.Redis.from_url(
                self._url, socket_connect_timeout=CONNECT_TIMEOUT, socket_timeout=CONNECT_TIMEOUT)
        try:
            self._publisher.publish(channel_for(envelope.get("project_id")), json.dumps(envelope))
        except redis.RedisError:
            logger.warning("event bus publish failed; Valkey unreachable", exc_info=True)
            return False
        return True

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._queues.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._queues.discard(queue)

    @property
    def subscribers(self) -> int:
        return len(self._queues)

    async def start(self) -> None:
        """Begin the pattern subscription on the running event loop."""
        if self._task is None or self._task.done():
            self._ready.clear()
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if self._publisher is not None:
            self._publisher.close()
            self._publisher = None

    async def wait_ready(self, timeout: float = 5.0) -> bool:
        """Wait until Valkey has confirmed the subscription."""
        try:
            await asyncio.wait_for(self._ready.wait(), timeout)
        except asyncio.TimeoutError:
            return False
        return True

    async def _run(self) -> None:
        while True:
            try:
                await self._consume()
            except (redis.RedisError, OSError):
                logger.warning("event bus subscription lost; retrying", exc_info=True)
            self._ready.clear()
            await asyncio.sleep(RETRY_SECONDS)

    async def _consume(self) -> None:
        client = aioredis.Redis.from_url(self._url, socket_connect_timeout=CONNECT_TIMEOUT)
        pubsub = client.pubsub()
        try:
            await pubsub.psubscribe(CHANNEL_PREFIX + "*")
            while True:
                message = await pubsub.get_message(timeout=POLL_SECONDS)
                if message is None:
                    continue
                if message["type"] == "psubscribe":
                    self._ready.set()
                elif message["type"] == "pmessage":
                    self._dispatch(message["data"])
        finally:
            await pubsub.aclose()
            await client.aclose()

    def _dispatch(self, raw: bytes | str) -> None:
        try:
            envelope = json.loads(raw)
        except (TypeError, ValueError):
            logger.warning("dropping malformed event envelope")
            return
        for queue in list(self._queues):
            try:
                queue.put_nowait(envelope)
            except asyncio.QueueFull:
                logger.warning("dropping event for slow subscriber")

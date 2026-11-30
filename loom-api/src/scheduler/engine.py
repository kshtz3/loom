"""Scheduler loop. Claims due jobs with row locks, runs them in threads, records outcomes."""
import asyncio
import logging
import time
from datetime import timedelta

import redis
from sqlalchemy import or_, select

from config import settings
from lib.db import session_scope
from lib.timeutil import utcnow
from models.system import Job
from lib import leader
from scheduler.jobs import HANDLERS, JOBS
from services import events, settings_store

logger = logging.getLogger(__name__)
STALE_RUN_SECONDS = 1800
# Strong references to in-flight job tasks; the event loop keeps only weak ones.
_running: set[asyncio.Task] = set()


def last_tick_age() -> float | None:
    """Seconds since the elected scheduler leader last ticked, read from the shared Valkey heartbeat."""
    return leader.heartbeat_age()


def ensure_jobs() -> None:
    """Create missing job rows and refresh descriptions. Safe to run from every replica."""
    with session_scope() as db:
        for spec in JOBS:
            row = db.get(Job, spec.name)
            if row is None:
                db.add(Job(name=spec.name, description=spec.description,
                           interval_seconds=spec.interval_seconds, next_run_at=utcnow()))
            else:
                row.description = spec.description


def clear_running_markers() -> None:
    """A new leader clears running markers left by the previous leader, which no longer holds the lease."""
    with session_scope() as db:
        for row in db.scalars(select(Job).where(Job.running_since.is_not(None))):
            row.running_since = None


def stale_after_seconds(inference_timeout: int) -> int:
    """A running marker is stale only after the longest model call plus slack, so planning that runs
    longer than the fixed limit is not claimed a second time."""
    return max(STALE_RUN_SECONDS, inference_timeout + 300)


def claim_due() -> list[str]:
    now = utcnow()
    with session_scope() as db:
        stale = now - timedelta(seconds=stale_after_seconds(int(settings_store.get(db, "inference_timeout_seconds"))))
        query = (select(Job).where(Job.enabled.is_(True), Job.paused.is_(False), Job.next_run_at <= now,
                                   or_(Job.running_since.is_(None), Job.running_since < stale))
                 .with_for_update(skip_locked=True))
        rows = list(db.scalars(query))
        for row in rows:
            row.running_since = now
            row.next_run_at = now + timedelta(seconds=row.interval_seconds)
        return [row.name for row in rows if row.name in HANDLERS]


def _record(name: str, outcome: str, detail: str, duration_ms: int) -> None:
    with session_scope() as db:
        row = db.get(Job, name)
        if row is None:
            return
        row.running_since, row.last_run_at = None, utcnow()
        row.last_outcome, row.last_detail = outcome, detail[:2000]
        row.last_duration_ms, row.run_count = duration_ms, row.run_count + 1
        row.failure_count = row.failure_count + 1 if outcome == "error" else 0
        if outcome == "error":
            events.record(db, "job.failed", f"Job {name} failed: {detail[:200]}", actor="scheduler")
        events.signal(db, "job.ran", {"name": name, "outcome": outcome})


async def execute(name: str) -> None:
    started = time.monotonic()
    try:
        detail = await asyncio.to_thread(HANDLERS[name])
        outcome = "ok"
    except Exception as exc:  # noqa: BLE001 - job boundary: record any failure, keep scheduler alive
        logger.exception("job %s failed", name)
        detail, outcome = f"{type(exc).__name__}: {exc}", "error"
    await asyncio.to_thread(_record, name, outcome, detail, int((time.monotonic() - started) * 1000))


async def tick() -> bool:
    """One scheduler pass. Only the elected leader claims jobs and publishes the heartbeat.

    Nothing here calls a model: a job handler that needs one fails or defers by itself, so durable
    reconciliation keeps running while every provider is down.
    """
    was_leader = leader.is_leader()
    if not await asyncio.to_thread(leader.campaign):
        return False
    if not was_leader:
        await asyncio.to_thread(clear_running_markers)
    await asyncio.to_thread(_publish)
    for name in await asyncio.to_thread(claim_due):
        task = asyncio.create_task(execute(name))
        _running.add(task)
        task.add_done_callback(_running.discard)
    return True


def _publish() -> None:
    try:
        leader.publish_heartbeat()
    except redis.RedisError:
        logger.warning("scheduler heartbeat not published; Valkey unreachable", exc_info=True)


async def run_forever() -> None:
    await asyncio.to_thread(ensure_jobs)
    logger.info("scheduler started tick=%.1fs jobs=%d", settings.scheduler_tick_seconds, len(JOBS))
    try:
        while True:
            try:
                await tick()
            except Exception:  # noqa: BLE001 - keep the loop alive across transient DB errors
                logger.exception("scheduler tick failed")
            await asyncio.sleep(settings.scheduler_tick_seconds)
    finally:
        await asyncio.to_thread(leader.resign)


def run_now(name: str) -> None:
    with session_scope() as db:
        row = db.get(Job, name)
        if row is not None:
            row.next_run_at = utcnow()
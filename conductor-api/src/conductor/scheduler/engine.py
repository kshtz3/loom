"""Scheduler loop. Claims due jobs with row locks, runs them in threads, records outcomes."""
import asyncio
import logging
import time
from datetime import timedelta

from sqlalchemy import or_, select

from conductor.config import settings
from conductor.lib.db import session_scope
from conductor.lib.timeutil import utcnow
from conductor.models import Job
from conductor.scheduler.jobs import HANDLERS, JOBS
from conductor.services import events

logger = logging.getLogger(__name__)
STALE_RUN_SECONDS = 1800
_last_tick: float = 0.0


def last_tick_age() -> float | None:
    return None if not _last_tick else round(time.monotonic() - _last_tick, 1)


def ensure_jobs() -> None:
    """Create missing job rows; clear stale running markers left by a previous process."""
    with session_scope() as db:
        for spec in JOBS:
            row = db.get(Job, spec.name)
            if row is None:
                db.add(Job(name=spec.name, description=spec.description,
                           interval_seconds=spec.interval_seconds, next_run_at=utcnow()))
            else:
                row.description, row.running_since = spec.description, None


def claim_due() -> list[str]:
    now = utcnow()
    stale = now - timedelta(seconds=STALE_RUN_SECONDS)
    with session_scope() as db:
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


async def run_forever() -> None:
    global _last_tick
    await asyncio.to_thread(ensure_jobs)
    logger.info("scheduler started tick=%.1fs jobs=%d", settings.scheduler_tick_seconds, len(JOBS))
    while True:
        _last_tick = time.monotonic()
        try:
            for name in await asyncio.to_thread(claim_due):
                asyncio.create_task(execute(name))
        except Exception:  # noqa: BLE001 - keep the loop alive across transient DB errors
            logger.exception("scheduler tick failed")
        await asyncio.sleep(settings.scheduler_tick_seconds)


def run_now(name: str) -> None:
    with session_scope() as db:
        row = db.get(Job, name)
        if row is not None:
            row.next_run_at = utcnow()
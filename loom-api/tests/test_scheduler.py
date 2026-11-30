"""Scheduler integration tests against the isolated `loom_test` database.

The engine loop is never started and no job handler is executed: the tests call
`claim_due`, `_record`, `ensure_jobs` and `run_now` directly. `claim_due` only
returns names that exist in `HANDLERS`, so rows use real job names, but nothing
here invokes the handlers themselves.

**Validates: Requirements 32.2, 32.3, 32.4, 32.5, 32.8, 45.2**
"""
from datetime import timedelta

from sqlalchemy import delete

from lib.db import session_scope
from lib.timeutil import utcnow
from models.comms import Event
from models.system import Job
from scheduler import engine
from scheduler.jobs import JOBS

NAME = "log_retention"
OTHER = "mission_monitor"
INTERVAL = 120


def _add_job(name: str, **fields) -> None:
    values = {"description": "test", "interval_seconds": INTERVAL,
              "next_run_at": utcnow() - timedelta(seconds=5)}
    values.update(fields)
    with session_scope() as db:
        db.add(Job(name=name, **values))


def _get(name: str) -> Job | None:
    with session_scope() as db:
        row = db.get(Job, name)
        if row is not None:
            db.expunge(row)
        return row


def test_due_job_is_claimed_once_and_rescheduled(db_clean_jobs):
    _add_job(NAME)
    before = utcnow()
    claimed = engine.claim_due()
    assert claimed == [NAME]
    row = _get(NAME)
    assert row.running_since is not None
    expected = before + timedelta(seconds=INTERVAL)
    assert abs((row.next_run_at - expected).total_seconds()) <= 5


def test_second_claim_returns_nothing(db_clean_jobs):
    _add_job(NAME)
    assert engine.claim_due() == [NAME]
    assert NAME not in engine.claim_due()


def test_paused_and_disabled_jobs_are_never_claimed(db_clean_jobs):
    _add_job(NAME, paused=True)
    _add_job(OTHER, enabled=False)
    assert engine.claim_due() == []
    assert _get(NAME).running_since is None
    assert _get(OTHER).running_since is None


def test_stale_running_marker_is_reclaimable(db_clean_jobs):
    stale = utcnow() - timedelta(seconds=engine.STALE_RUN_SECONDS + 60)
    fresh = utcnow() - timedelta(seconds=30)
    _add_job(NAME, running_since=stale)
    _add_job(OTHER, running_since=fresh)
    assert engine.claim_due() == [NAME]
    assert _get(NAME).running_since > stale
    assert _get(OTHER).running_since == fresh


def test_record_updates_counters(db_clean_jobs):
    _add_job(NAME, running_since=utcnow())
    try:
        engine._record(NAME, "error", "boom", 12)
        row = _get(NAME)
        assert row.running_since is None
        assert (row.run_count, row.failure_count) == (1, 1)
        assert (row.last_outcome, row.last_detail, row.last_duration_ms) == ("error", "boom", 12)
        assert row.last_run_at is not None
        engine._record(NAME, "ok", "fine", 3)
        row = _get(NAME)
        assert (row.run_count, row.failure_count, row.last_outcome) == (2, 0, "ok")
    finally:
        with session_scope() as db:
            db.execute(delete(Event).where(Event.kind == "job.failed",
                                           Event.summary.like(f"Job {NAME} failed%")))


def test_ensure_jobs_creates_rows_and_keeps_running_markers(db_clean_jobs):
    started = utcnow()
    _add_job(NAME, running_since=started, description="old")
    engine.ensure_jobs()
    with session_scope() as db:
        rows = {row.name: (row.running_since, row.description) for row in db.query(Job)}
    assert set(rows) == {spec.name for spec in JOBS}
    spec = next(s for s in JOBS if s.name == NAME)
    assert rows[NAME] == (started, spec.description)


def test_new_leader_clears_running_markers(db_clean_jobs):
    _add_job(NAME, running_since=utcnow())
    engine.clear_running_markers()
    assert _get(NAME).running_since is None


def test_run_now_makes_job_due(db_clean_jobs):
    _add_job(NAME, next_run_at=utcnow() + timedelta(hours=1))
    assert engine.claim_due() == []
    engine.run_now(NAME)
    assert engine.claim_due() == [NAME]

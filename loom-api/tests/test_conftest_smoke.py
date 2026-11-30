"""Smoke checks for the isolated test database set up in conftest.py."""
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from config import settings
from lib.db import engine, session_scope
from models.system import Job


def _job_count() -> int:
    with session_scope() as session:
        return session.scalar(select(func.count()).select_from(Job))


def test_engine_uses_loom_test_database():
    assert engine.url.database == "loom_test"
    assert make_url(settings.database_url).database == "loom_test"


def test_db_clean_jobs_starts_empty_and_accepts_rows(db_clean_jobs):
    assert _job_count() == 0
    with session_scope() as session:
        session.add(Job(name="smoke_job", interval_seconds=5))
    assert _job_count() == 1


def test_db_clean_jobs_removed_previous_rows(db_clean_jobs):
    assert _job_count() == 0

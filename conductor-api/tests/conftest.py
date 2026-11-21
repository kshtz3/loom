"""Shared test setup: point Conductor at an isolated `conductor_test` database.

The database URL is rewritten before any `conductor` module is imported, because
`conductor.lib.db` builds its engine at import time from `settings.database_url`.
The live `conductor` database is never touched by tests.
"""
import os

import pytest
from sqlalchemy import delete
from sqlalchemy.engine import URL, make_url

TEST_DB_NAME = "conductor_test"
LIVE_DB_NAME = "conductor"


def _test_url() -> URL:
    raw = os.environ.get("CONDUCTOR_DATABASE_URL", "")
    if not raw:
        pytest.exit("CONDUCTOR_DATABASE_URL is not set; refusing to guess a database", returncode=2)
    url = make_url(raw).set(database=TEST_DB_NAME)
    if url.database == LIVE_DB_NAME:
        pytest.exit("Test database resolves to the live 'conductor' database; aborting", returncode=2)
    return url


def _ensure_database(url: URL) -> None:
    """Create the test database on the same server when it does not exist yet."""
    if not url.get_backend_name().startswith("postgresql"):
        return
    import psycopg
    from psycopg import sql

    admin = url.set(drivername="postgresql", database="postgres")
    dsn = admin.render_as_string(hide_password=False)
    with psycopg.connect(dsn, autocommit=True) as conn:
        found = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (url.database,)
        ).fetchone()
        if found is None:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(url.database)))


def _bootstrap() -> None:
    url = _test_url()
    _ensure_database(url)
    os.environ["CONDUCTOR_DATABASE_URL"] = url.render_as_string(hide_password=False)


_bootstrap()

import conductor.models  # noqa: E402,F401  registers every table on Base.metadata
from conductor.lib.db import Base, engine, session_scope  # noqa: E402
from conductor.models import Job  # noqa: E402

if engine.url.database != TEST_DB_NAME:
    pytest.exit(
        f"Conductor engine is bound to '{engine.url.database}', not '{TEST_DB_NAME}'; aborting",
        returncode=2,
    )

Base.metadata.create_all(engine)


def _clear_jobs() -> None:
    with session_scope() as session:
        session.execute(delete(Job))


@pytest.fixture
def db_clean_jobs():
    """Empty the `jobs` table in `conductor_test` before and after the test."""
    _clear_jobs()
    yield
    _clear_jobs()

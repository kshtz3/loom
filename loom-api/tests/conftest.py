"""Shared test setup: point Loom at an isolated `loom_test` database.

The database URL is rewritten before any application module is imported, because
`lib.db` builds its engine at import time from `settings.database_url`.
The live `loom` database is never touched by tests.
"""
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest
from sqlalchemy import delete
from sqlalchemy.engine import URL, make_url

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

TEST_DB_NAME = "loom_test"
LIVE_DB_NAME = "loom"


def _test_url() -> URL:
    raw = os.environ.get("LOOM_DATABASE_URL", "")
    if not raw:
        pytest.exit("LOOM_DATABASE_URL is not set; refusing to guess a database", returncode=2)
    url = make_url(raw).set(database=TEST_DB_NAME)
    if url.database == LIVE_DB_NAME:
        pytest.exit("Test database resolves to the live 'loom' database; aborting", returncode=2)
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


TEST_VALKEY_DB = 15


def _isolate_valkey() -> None:
    """Point tests at their own Valkey database so kill switch and lease keys never touch the live stack."""
    parts = urlsplit(os.environ.get("LOOM_VALKEY_URL", "") or "redis://loom-redis:6379/0")
    os.environ["LOOM_VALKEY_URL"] = urlunsplit(parts._replace(path=f"/{TEST_VALKEY_DB}"))


def _bootstrap() -> None:
    url = _test_url()
    _ensure_database(url)
    os.environ["LOOM_DATABASE_URL"] = url.render_as_string(hide_password=False)
    _isolate_valkey()


_bootstrap()

import models  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import text  # noqa: E402
from lib.db import Base, engine, session_scope  # noqa: E402
from models.system import Job  # noqa: E402

models.register_all_tables()

if engine.url.database != TEST_DB_NAME:
    pytest.exit(
        f"Loom engine is bound to '{engine.url.database}', not '{TEST_DB_NAME}'; aborting",
        returncode=2,
    )

def _migrate_test_database() -> None:
    """Rebuild the isolated test schema from the Alembic head (create_all is never used)."""
    with engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            connection.execute(text("DROP SCHEMA public CASCADE"))
            connection.execute(text("CREATE SCHEMA public"))
            # A recreated schema loses the default USAGE grant that the restricted audit role needs.
            connection.execute(text("GRANT USAGE ON SCHEMA public TO PUBLIC"))
        else:
            Base.metadata.drop_all(connection)
            connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        cfg = Config()
        cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "head")

_migrate_test_database()


def _clear_jobs() -> None:
    with session_scope() as session:
        session.execute(delete(Job))


@pytest.fixture
def db_clean_jobs():
    """Empty the `jobs` table in `loom_test` before and after the test."""
    _clear_jobs()
    yield
    _clear_jobs()

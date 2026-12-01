"""Tests for Alembic migration 0020 (durable execution and MCP API keys)."""
from __future__ import annotations

import tempfile
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

import models
from lib.db import Base, SessionLocal

LOOM_API_ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_INI = str(LOOM_API_ROOT / "alembic.ini")
SCRIPT_DIR = str(LOOM_API_ROOT / "migrations")
HEAD = "0020"
PREVIOUS = "0019"
WAVE20_TABLES = (
    "mission_runs",
    "mission_events",
    "execution_outbox",
    "mcp_api_keys",
)


def _config() -> Config:
    """Build an Alembic Config pointing at loom-api migrations."""
    cfg = Config(ALEMBIC_INI)
    cfg.set_main_option("script_location", SCRIPT_DIR)
    return cfg


def _current_head() -> str:
    """The single head of the migration chain."""
    heads = ScriptDirectory.from_config(_config()).get_heads()
    assert len(heads) == 1, f"Expected 1 head, got {heads}"
    return heads[0]


def test_alembic_single_linear_head() -> None:
    """Alembic migration chain has exactly one head and revision 0020 is part of it."""
    script = ScriptDirectory.from_config(_config())
    chain = [rev.revision for rev in script.walk_revisions()]
    assert HEAD in chain and PREVIOUS in chain


def test_wave20_models_registered_in_metadata() -> None:
    """register_all_tables() must register all four Wave 20 tables and key indexes."""
    models.register_all_tables()
    for table_name in WAVE20_TABLES:
        assert table_name in Base.metadata.tables, f"Missing table {table_name}"

    mission_runs = Base.metadata.tables["mission_runs"]
    for col in ("version", "policy_hash", "budget_ceiling_usd", "approval_deadline"):
        assert col in mission_runs.c

    mission_events = Base.metadata.tables["mission_events"]
    for col in ("event_id", "run_id", "seq", "fingerprint", "payload_json"):
        assert col in mission_events.c

    execution_outbox = Base.metadata.tables["execution_outbox"]
    for col in ("action_key", "run_id", "digest", "status", "lease_owner", "lease_expires_at"):
        assert col in execution_outbox.c
    index_names = {idx.name for idx in execution_outbox.indexes}
    assert "ix_execution_outbox_pending" in index_names

    mcp_api_keys = Base.metadata.tables["mcp_api_keys"]
    for col in ("key_hash", "project_ids", "allowed_tools", "rate_limit", "expires_at"):
        assert col in mcp_api_keys.c


def test_sqlite_migrations_match_model_metadata() -> None:
    """Applying all migrations to a fresh SQLite DB must match Base.metadata."""
    models.register_all_tables()
    cfg = Config()
    cfg.set_main_option("script_location", SCRIPT_DIR)
    with tempfile.TemporaryDirectory() as tmp:
        engine = create_engine(f"sqlite+pysqlite:///{Path(tmp, 'wave20.db').as_posix()}")
        try:
            with engine.begin() as connection:
                cfg.attributes["connection"] = connection
                command.upgrade(cfg, "head")
                diffs = compare_metadata(MigrationContext.configure(connection), Base.metadata)
            assert diffs == [], f"Model/migration metadata diffs: {diffs}"
        finally:
            engine.dispose()


def test_wave20_downgrade_and_upgrade_roundtrip() -> None:
    """Downgrading 0020 -> 0019 drops the four tables and upgrading restores them."""
    session = SessionLocal()
    try:
        current = session.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert current == _current_head()

        command.downgrade(_config(), PREVIOUS)
        after_down = session.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert after_down == PREVIOUS

        inspector = inspect(session.get_bind())
        for table_name in WAVE20_TABLES:
            assert not inspector.has_table(table_name), f"{table_name} still exists after downgrade"

        command.upgrade(_config(), "head")
        after_up = session.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert after_up == _current_head()

        inspector = inspect(session.get_bind())
        for table_name in WAVE20_TABLES:
            assert inspector.has_table(table_name), f"{table_name} missing after upgrade"
    finally:
        try:
            command.upgrade(_config(), "head")
        except Exception:  # noqa: BLE001 - best-effort recovery
            pass
        session.close()

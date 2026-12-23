"""Tests for Alembic migration 0026 (ChatMessage.metadata_json persistence)."""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, delete, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

import models
from lib.db import Base, engine as app_engine
from lib.timeutil import utcnow
from models.comms import ChatMessage

LOOM_API_ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_INI = str(LOOM_API_ROOT / "alembic.ini")
SCRIPT_DIR = str(LOOM_API_ROOT / "migrations")
HEAD = "0026"
PREVIOUS = "0025"

SAMPLE_METADATA: dict[str, Any] = {
    "provider": "openai",
    "model": "gpt-4.1",
    "reasoning": "Inspected repository state before replying.",
    "tool_calls": [
        {"id": "call-1", "name": "read_file", "arguments": {"path": "README.md"}, "status": "ok"},
    ],
    "workflow_id": "wf-aide-123",
    "mode": "agent",
    "reasoning_effort": "medium",
    "latency_ms": 412,
    "usage": {"prompt_tokens": 120, "completion_tokens": 48, "total_tokens": 168},
}


def _config(connection: Any | None = None) -> Config:
    """Build an Alembic Config pointing at loom-api migrations."""
    cfg = Config(ALEMBIC_INI)
    cfg.set_main_option("script_location", SCRIPT_DIR)
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def _current_revision(db_engine: Engine) -> str | None:
    """Read the active Alembic revision from alembic_version."""
    with db_engine.connect() as conn:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()


def _assert_metadata_column(db_engine: Engine, *, expected: bool) -> None:
    """Assert presence and nullability of chat_messages.metadata_json."""
    with db_engine.connect() as conn:
        columns = {col["name"]: col for col in inspect(conn).get_columns("chat_messages")}
    if expected:
        assert "metadata_json" in columns
        assert columns["metadata_json"]["nullable"] is True
    else:
        assert "metadata_json" not in columns


def _verify_metadata_roundtrip(db_engine: Engine, project_id: str) -> list[int]:
    """Insert metadata-rich and null-metadata chat rows, reload from DB, and return row IDs."""
    with Session(db_engine) as db:
        rich_msg = ChatMessage(
            project_id=project_id,
            role="assistant",
            content="Completed analysis.",
            metadata_json=SAMPLE_METADATA,
        )
        plain_msg = ChatMessage(
            project_id=project_id,
            role="user",
            content="Status update?",
            metadata_json=None,
        )
        db.add_all([rich_msg, plain_msg])
        db.commit()
        created_ids = [rich_msg.id, plain_msg.id]

    with Session(db_engine) as db:
        reloaded_rich = db.get(ChatMessage, created_ids[0])
        reloaded_plain = db.get(ChatMessage, created_ids[1])
        assert reloaded_rich is not None
        assert reloaded_rich.metadata_json == SAMPLE_METADATA
        for key in (
            "provider",
            "model",
            "reasoning",
            "tool_calls",
            "workflow_id",
            "mode",
            "reasoning_effort",
            "latency_ms",
            "usage",
        ):
            assert key in reloaded_rich.metadata_json
        assert reloaded_plain is not None
        assert reloaded_plain.metadata_json is None
    return created_ids


def test_alembic_single_linear_head() -> None:
    """Alembic migration chain must have one linear head containing 0026 over 0025."""
    script = ScriptDirectory.from_config(_config())
    heads = script.get_heads()
    assert len(heads) == 1, f"Expected single linear head, got {heads}"
    rev = script.get_revision(HEAD)
    assert rev is not None
    assert rev.down_revision == PREVIOUS
    chain = [item.revision for item in script.walk_revisions()]
    assert HEAD in chain and PREVIOUS in chain


def test_chat_message_orm_metadata_column() -> None:
    """register_all_tables() registers nullable metadata_json on chat_messages."""
    models.register_all_tables()
    table = Base.metadata.tables["chat_messages"]
    assert "metadata_json" in table.c
    assert table.c["metadata_json"].nullable is True


def test_sqlite_upgrade_downgrade_and_metadata_roundtrip() -> None:
    """SQLite 0025 -> 0026 -> round-trip -> 0025 -> 0026 matches ORM metadata."""
    models.register_all_tables()
    with tempfile.TemporaryDirectory() as tmp:
        db_url = f"sqlite+pysqlite:///{Path(tmp, 'chat_meta_0026.db').as_posix()}"
        sqlite_engine = create_engine(db_url)
        try:
            with sqlite_engine.begin() as conn:
                command.upgrade(_config(conn), PREVIOUS)
                conn.execute(
                    text(
                        "INSERT INTO chat_messages (project_id, role, content, created_at) "
                        "VALUES (:project_id, :role, :content, :created_at)"
                    ),
                    {
                        "project_id": "proj-meta-sqlite",
                        "role": "user",
                        "content": "Legacy message before 0026",
                        "created_at": utcnow(),
                    },
                )

            with sqlite_engine.begin() as conn:
                command.upgrade(_config(conn), "head")
                diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
                assert diffs == [], f"Model/migration metadata diffs after upgrade: {diffs}"

            _assert_metadata_column(sqlite_engine, expected=True)
            with Session(sqlite_engine) as db:
                legacy = db.scalar(
                    select(ChatMessage).where(ChatMessage.project_id == "proj-meta-sqlite")
                )
                assert legacy is not None
                assert legacy.metadata_json is None

            _verify_metadata_roundtrip(sqlite_engine, "proj-meta-sqlite")

            with sqlite_engine.begin() as conn:
                command.downgrade(_config(conn), PREVIOUS)
            _assert_metadata_column(sqlite_engine, expected=False)
            with sqlite_engine.connect() as conn:
                count = conn.execute(
                    text("SELECT count(*) FROM chat_messages WHERE project_id = :pid"),
                    {"pid": "proj-meta-sqlite"},
                ).scalar()
                assert count == 3

            with sqlite_engine.begin() as conn:
                command.upgrade(_config(conn), "head")
                diffs_reup = compare_metadata(MigrationContext.configure(conn), Base.metadata)
                assert diffs_reup == [], f"Model/migration metadata diffs after re-upgrade: {diffs_reup}"
            _assert_metadata_column(sqlite_engine, expected=True)
        finally:
            sqlite_engine.dispose()


@pytest.mark.skipif(app_engine.dialect.name != "postgresql", reason="Postgres migration roundtrip check")
def test_postgres_roundtrip_and_metadata_persistence() -> None:
    """Verify Postgres 0026 -> 0025 -> 0026 roundtrip and JSON metadata persistence on loom_test."""
    assert app_engine.url.database != "loom", "Refusing to run migration test against live loom DB"
    models.register_all_tables()
    created_ids: list[int] = []
    try:
        original_rev = _current_revision(app_engine)
        assert original_rev is not None
        _assert_metadata_column(app_engine, expected=True)
        created_ids = _verify_metadata_roundtrip(app_engine, "proj-meta-pg")

        command.downgrade(_config(), PREVIOUS)
        assert _current_revision(app_engine) == PREVIOUS
        _assert_metadata_column(app_engine, expected=False)

        command.upgrade(_config(), HEAD)
        assert _current_revision(app_engine) == HEAD
        _assert_metadata_column(app_engine, expected=True)

        command.upgrade(_config(), "head")
        assert _current_revision(app_engine) == original_rev
    finally:
        try:
            command.upgrade(_config(), "head")
        except Exception:  # noqa: BLE001 - best-effort recovery
            pass
        if created_ids:
            with Session(app_engine) as db:
                db.execute(delete(ChatMessage).where(ChatMessage.id.in_(created_ids)))
                db.commit()

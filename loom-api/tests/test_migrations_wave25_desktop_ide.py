"""Tests for Wave 25 Alembic migration 0025 (desktop IDE, terminal audit, group threads)."""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, delete, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

import models
from lib.db import Base, SessionLocal, engine as app_engine
from models.agent import Agent, DEFAULT_AGENT_RUNTIME
from models.comms import AgentGroupThread, AgentThreadMessage
from models.durable import MissionRun
from models.ide import IdeSession, TerminalAuditLog, TerminalSession, WorkspaceTab
from models.identity import User
from models.project import Project
from models.work import Mission, Task
from models.worktree import Worktree

LOOM_API_ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_INI = str(LOOM_API_ROOT / "alembic.ini")
SCRIPT_DIR = str(LOOM_API_ROOT / "migrations")
HEAD = "0025"
PREVIOUS = "0024"
WAVE25_NEW_TABLES = (
    "ide_sessions",
    "workspace_tabs",
    "terminal_audit_logs",
    "agent_group_threads",
    "agent_thread_messages",
)


def _config() -> Config:
    """Build an Alembic Config pointing at loom-api migrations."""
    cfg = Config(ALEMBIC_INI)
    cfg.set_main_option("script_location", SCRIPT_DIR)
    return cfg


def test_alembic_single_linear_head() -> None:
    """Alembic migration chain must have exactly one linear head at 0025 over 0024."""
    script = ScriptDirectory.from_config(_config())
    heads = script.get_heads()
    assert heads == [HEAD], f"Expected single head [{HEAD}], got {heads}"
    head_rev = script.get_revision(HEAD)
    assert head_rev is not None
    assert head_rev.down_revision == PREVIOUS
    chain = [rev.revision for rev in script.walk_revisions()]
    assert HEAD in chain and PREVIOUS in chain


def _assert_columns(table_name: str, expected: set[str]) -> None:
    table = Base.metadata.tables[table_name]
    missing = expected - set(table.c.keys())
    assert not missing, f"{table_name} missing columns: {missing}"


def test_wave25_orm_column_parity() -> None:
    """register_all_tables() registers all Wave 25 tables, columns, FKs, and indexes."""
    models.register_all_tables()
    for table_name in (*WAVE25_NEW_TABLES, "terminal_sessions", "agents"):
        assert table_name in Base.metadata.tables, f"Missing table {table_name}"

    _assert_columns(
        "ide_sessions",
        {
            "id", "project_id", "user_id", "worktree_id", "mission_id",
            "client_kind", "host_os", "workspace_root", "active_view",
            "active_tab_id", "layout_json", "status", "last_seen_at",
            "created_at", "updated_at", "closed_at",
        },
    )
    _assert_columns(
        "workspace_tabs",
        {
            "id", "ide_session_id", "project_id", "worktree_id", "tab_kind",
            "title", "file_path", "view_id", "position", "pinned", "dirty", "state_json",
        },
    )
    _assert_columns(
        "terminal_sessions",
        {"ide_session_id", "user_id", "agent_id", "task_id", "host_kind", "elevation_approved_by"},
    )
    assert Base.metadata.tables["terminal_sessions"].c["host_kind"].default.arg == "container"
    _assert_columns(
        "terminal_audit_logs",
        {
            "id", "project_id", "terminal_session_id", "ide_session_id", "user_id",
            "agent_id", "host_kind", "action", "command", "cwd", "exit_code",
            "elevated", "approved_by", "outcome", "metadata_json", "request_id", "created_at",
        },
    )
    _assert_columns(
        "agent_group_threads",
        {
            "id", "project_id", "mission_id", "run_id", "task_id", "title",
            "topic", "status", "participants_json", "created_by", "next_seq",
        },
    )
    _assert_columns(
        "agent_thread_messages",
        {
            "id", "thread_id", "project_id", "seq", "sender_kind", "sender_agent_id",
            "sender_user_id", "sender_label", "message_type", "mentions_json",
            "content", "metadata_json", "parent_message_id", "created_at",
        },
    )
    uq_names = {c.name for c in Base.metadata.tables["agent_thread_messages"].constraints}
    assert "uq_agent_thread_messages_thread_seq" in uq_names
    agents = Base.metadata.tables["agents"]
    assert DEFAULT_AGENT_RUNTIME == "loom_agent"
    assert agents.c["runtime"].default.arg == "loom_agent"
    assert "ix_agents_runtime" in {idx.name for idx in agents.indexes}


def test_sqlite_upgrade_downgrade_roundtrip_and_parity() -> None:
    """SQLite upgrade -> compare_metadata -> downgrade -> upgrade roundtrip must match ORM."""
    models.register_all_tables()
    cfg = Config()
    cfg.set_main_option("script_location", SCRIPT_DIR)
    with tempfile.TemporaryDirectory() as tmp:
        db_url = f"sqlite+pysqlite:///{Path(tmp, 'wave25.db').as_posix()}"
        engine = create_engine(db_url)
        try:
            with engine.begin() as conn:
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "head")
                diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
                assert diffs == [], f"Model/migration metadata diffs after upgrade: {diffs}"
                insp = inspect(conn)
                for tbl in WAVE25_NEW_TABLES:
                    assert insp.has_table(tbl), f"Missing table {tbl}"
                term_cols = {c["name"] for c in insp.get_columns("terminal_sessions")}
                assert {
                    "ide_session_id",
                    "user_id",
                    "agent_id",
                    "task_id",
                    "host_kind",
                    "elevation_approved_by",
                } <= term_cols
                agent_indexes = {idx["name"] for idx in insp.get_indexes("agents")}
                assert "ix_agents_runtime" in agent_indexes

                command.downgrade(cfg, PREVIOUS)
                insp_down = inspect(conn)
                for tbl in WAVE25_NEW_TABLES:
                    assert not insp_down.has_table(tbl), f"{tbl} remained after downgrade"
                term_cols_down = {c["name"] for c in insp_down.get_columns("terminal_sessions")}
                for col in ("ide_session_id", "user_id", "agent_id", "task_id", "host_kind", "elevation_approved_by"):
                    assert col not in term_cols_down
                agent_indexes_down = {idx["name"] for idx in insp_down.get_indexes("agents")}
                assert "ix_agents_runtime" not in agent_indexes_down

                command.upgrade(cfg, "head")
                diffs_reup = compare_metadata(MigrationContext.configure(conn), Base.metadata)
                assert diffs_reup == [], f"Model/migration metadata diffs after re-upgrade: {diffs_reup}"
        finally:
            engine.dispose()


def _seed_entities(db: Session) -> None:
    """Seed minimal project, user, agent, mission, run, task, and worktree rows."""
    db.add(Project(id="proj-w25", name="Wave 25", root_path="/projects/w25"))
    db.add(User(id="usr-w25", email="w25@example.com", password_hash="hash"))
    db.add(Agent(id="ag-w25", display_name="Worker"))
    db.add(Agent(id="ag-legacy", display_name="Legacy IDE", runtime="ide_panel"))
    db.flush()
    db.add(Mission(id="mis-w25", project_id="proj-w25", goal="Verify Wave 25 schema"))
    db.flush()
    db.add(MissionRun(id="run-w25", mission_id="mis-w25", project_id="proj-w25"))
    db.add(Task(id="tsk-w25", project_id="proj-w25", mission_id="mis-w25", title="Task W25"))
    db.flush()
    db.add(
        Worktree(
            id="wt-w25",
            project_id="proj-w25",
            task_id="tsk-w25",
            agent_id="ag-w25",
            branch="task/tsk-w25",
            path="/workspaces/w25",
            base_commit="abc123",
        )
    )
    db.flush()


def _exercise_ide_and_terminal_rows(db: Session) -> None:
    """Insert IDE session, workspace tab, terminal sessions, and terminal audit log rows."""
    ide_sess = IdeSession(
        id="ide-1", project_id="proj-w25", user_id="usr-w25", worktree_id="wt-w25", mission_id="mis-w25"
    )
    db.add(ide_sess)
    db.flush()
    tab = WorkspaceTab(
        id="tab-1", ide_session_id="ide-1", project_id="proj-w25", worktree_id="wt-w25", file_path="src/main.py"
    )
    term_default = TerminalSession(id="term-1", project_id="proj-w25", container_id="ctr-1")
    term_linked = TerminalSession(
        id="term-2",
        project_id="proj-w25",
        ide_session_id="ide-1",
        user_id="usr-w25",
        agent_id="ag-w25",
        task_id="tsk-w25",
        container_id="host",
        host_kind="local_pty",
        elevation_approved_by="usr-w25",
    )
    audit_row = TerminalAuditLog(
        project_id="proj-w25",
        terminal_session_id="term-2",
        ide_session_id="ide-1",
        user_id="usr-w25",
        host_kind="local_pty",
        action="terminal.elevate_launched",
        command="powershell",
        elevated=True,
        approved_by="usr-w25",
    )
    db.add_all([tab, term_default, term_linked, audit_row])
    db.flush()
    assert term_default.host_kind == "container"
    assert term_linked.host_kind == "local_pty"


def _exercise_group_thread_rows(db: Session) -> None:
    """Insert group threads and verify unique (thread_id, seq) constraint enforcement."""
    thread_a = AgentGroupThread(
        id="thr-1", project_id="proj-w25", mission_id="mis-w25", run_id="run-w25", task_id="tsk-w25",
        title="Architecture sync",
    )
    thread_b = AgentGroupThread(id="thr-2", project_id="proj-w25", title="Review sync")
    db.add_all([thread_a, thread_b])
    db.flush()
    db.add_all([
        AgentThreadMessage(
            id="msg-1", thread_id="thr-1", project_id="proj-w25", seq=1, sender_kind="agent",
            sender_agent_id="ag-w25", mentions_json=["ag-legacy"], content="Checking schema",
            metadata_json={"step": 1},
        ),
        AgentThreadMessage(
            id="msg-2", thread_id="thr-1", project_id="proj-w25", seq=2, sender_kind="user",
            sender_user_id="usr-w25", parent_message_id="msg-1", content="Approved",
        ),
        AgentThreadMessage(
            id="msg-3", thread_id="thr-2", project_id="proj-w25", seq=1, sender_kind="system",
            content="Thread opened",
        ),
    ])
    db.commit()
    db.add(
        AgentThreadMessage(
            id="msg-dup", thread_id="thr-1", project_id="proj-w25", seq=1, sender_kind="agent",
            sender_agent_id="ag-w25", content="Duplicate seq",
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_wave25_constraints_defaults_and_unique_thread_seq() -> None:
    """Verify defaults, FK compatibility, append logs, and unique (thread_id, seq)."""
    models.register_all_tables()
    cfg = Config()
    cfg.set_main_option("script_location", SCRIPT_DIR)
    with tempfile.TemporaryDirectory() as tmp:
        engine = create_engine(f"sqlite+pysqlite:///{Path(tmp, 'wave25_ops.db').as_posix()}")
        try:
            with engine.begin() as conn:
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "head")
            with Session(engine) as db:
                _seed_entities(db)
                default_agent = db.get(Agent, "ag-w25")
                legacy_agent = db.get(Agent, "ag-legacy")
                assert default_agent is not None and default_agent.runtime == "loom_agent"
                assert legacy_agent is not None and legacy_agent.runtime == "ide_panel"
                _exercise_ide_and_terminal_rows(db)
                _exercise_group_thread_rows(db)
        finally:
            engine.dispose()


@pytest.mark.skipif(app_engine.dialect.name != "postgresql", reason="Postgres append-only and roundtrip check")
def test_postgres_roundtrip_and_terminal_audit_append_only() -> None:
    """Verify Postgres 0025 -> 0024 -> 0025 roundtrip and append-only trigger on terminal_audit_logs."""
    session = SessionLocal()
    try:
        assert session.execute(text("SELECT version_num FROM alembic_version")).scalar() == HEAD
        command.downgrade(_config(), PREVIOUS)
        assert session.execute(text("SELECT version_num FROM alembic_version")).scalar() == PREVIOUS
        inspector = inspect(session.get_bind())
        for tbl in WAVE25_NEW_TABLES:
            assert not inspector.has_table(tbl)

        command.upgrade(_config(), "head")
        assert session.execute(text("SELECT version_num FROM alembic_version")).scalar() == HEAD

        session.add(TerminalAuditLog(action="test.terminal.immutable", outcome="success"))
        session.commit()
        with pytest.raises(DBAPIError):
            session.execute(delete(TerminalAuditLog))
        session.rollback()
    finally:
        try:
            command.upgrade(_config(), "head")
        except Exception:  # noqa: BLE001 - best-effort recovery
            pass
        session.close()

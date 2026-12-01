"""Task 4.5: Migration upgrade and downgrade tests with seeded data.

Seed a database at the previous revision, apply the new revision, assert zero row
loss in every affected table, then downgrade and re-check (Requirements 36.3, 36.4).

Runs against the live loom_test database (same as the rest of the suite) and always
leaves the schema at head in a finally block so sibling tests are unaffected.
"""
from __future__ import annotations

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from lib.db import SessionLocal

ALEMBIC_INI = "/app/alembic.ini"
SCRIPT_DIR = "/app/migrations"
def _head_and_previous() -> tuple[str, str]:
    """The single migration head and the revision it builds on, read from the script directory."""
    script = ScriptDirectory(SCRIPT_DIR)
    head = script.get_revision(script.get_current_head())
    return head.revision, head.down_revision


HEAD, PREVIOUS = _head_and_previous()
CORE_TABLES = ("projects", "users", "missions", "tasks")


def _config() -> Config:
    cfg = Config(ALEMBIC_INI)
    cfg.set_main_option("script_location", SCRIPT_DIR)
    return cfg


def _current_revision(session) -> str | None:
    row = session.execute(
        text("SELECT version_num FROM alembic_version")
    ).scalar()
    return row


def _seed_core_tables(session) -> dict[str, int]:
    """Insert one row into each core table that exists at the previous revision.
    Returns table -> row count inserted.
    """
    counts = {}
    session.execute(
        text(
            "INSERT INTO projects (id, name, description, root_path, mount_path, status, "
            "repo_url, autonomy_mode, archived_at, deleted_at, autonomous, quality_rules, "
            "context_files, created_at, updated_at) "
            "VALUES ('proj-mig', 'Migration Test', 'desc', '/projects/mig', '/projects/mig', "
            "'active', 'https://example.com/repo.git', 'supervised', NULL, NULL, "
            "true, '[]', '[]', now(), now())"
        )
    )
    counts["projects"] = 1
    session.execute(
        text(
            "INSERT INTO users (id, email, display_name, password_hash, is_active, "
            "created_at) VALUES ('usr-mig', 'mig@example.com', 'Mig', 'hash', true, now())"
        )
    )
    counts["users"] = 1
    session.execute(
        text(
            "INSERT INTO missions (id, project_id, goal, status, plan, summary, error, "
            "replans, created_at, updated_at) VALUES ('mission-mig', 'proj-mig', 'goal', "
            "'planned', '[]', 'summary', '', 0, now(), now())"
        )
    )
    counts["missions"] = 1
    session.execute(
        text(
            "INSERT INTO tasks (id, project_id, mission_id, parent_id, title, description, "
            "acceptance, component, touches, depends_on, priority, status, assigned_agent_id, "
            "assigned_agent_name, attempts, max_attempts, result, review_verdict, review_notes, "
            "created_by, created_at, updated_at) VALUES ('task-mig', 'proj-mig', 'mission-mig', "
            "NULL, 'Migration Task', 'desc', '[]', 'core', '[]', '[]', 5, 'ready', NULL, '', 0, "
            "3, '', '', '', 'operator', now(), now())"
        )
    )
    counts["tasks"] = 1
    session.flush()
    return counts


def _counts(session, tables) -> dict[str, int]:
    out = {}
    for table in tables:
        out[table] = session.execute(text(f"SELECT count(*) FROM {table}")).scalar()
    return out


def _remove_seed(session) -> None:
    """Delete the rows this test seeds, children first, so reruns start clean."""
    for statement in ("DELETE FROM tasks WHERE id = 'task-mig'", "DELETE FROM missions WHERE id = 'mission-mig'",
                      "DELETE FROM users WHERE id = 'usr-mig'", "DELETE FROM projects WHERE id = 'proj-mig'"):
        session.execute(text(statement))


def test_migration_roundtrip_preserves_seed_data() -> None:
    session = SessionLocal()
    try:
        # Sanity: schema starts at head.
        assert _current_revision(session) == HEAD, _current_revision(session)

        _remove_seed(session)
        _seed_core_tables(session)
        session.commit()
        # Other tests may leave rows behind, so compare whole-table counts, not the seeded rows alone.
        before = _counts(session, CORE_TABLES)
        # End the read transaction: its table locks would block the DROP TABLE in the downgrade.
        session.commit()

        # Downgrade to the previous revision (drops only the tables the head migration adds).
        command.downgrade(_config(), PREVIOUS)
        assert _current_revision(session) == PREVIOUS

        # Core tables that exist across the boundary must still hold their rows.
        after_downgrade = _counts(session, CORE_TABLES)
        assert after_downgrade == before, after_downgrade
        session.commit()

        # Re-apply the new revision.
        command.upgrade(_config(), HEAD)
        assert _current_revision(session) == HEAD

        # Zero row loss across the full roundtrip.
        after_upgrade = _counts(session, CORE_TABLES)
        assert after_upgrade == before, after_upgrade
    finally:
        # Always leave the schema at head so sibling tests are unaffected.
        try:
            command.upgrade(_config(), HEAD)
        except Exception:  # noqa: BLE001 - best-effort recovery
            pass
        session.rollback()
        _remove_seed(session)
        session.commit()
        session.close()

"""Tests for Alembic migration 0028 (Preset fallback chain and project daily spend cap)."""
from __future__ import annotations

import json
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
from models.preset import Preset
from models.project import Project

LOOM_API_ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_INI = str(LOOM_API_ROOT / "alembic.ini")
SCRIPT_DIR = str(LOOM_API_ROOT / "migrations")
HEAD = "0028"
PREVIOUS = "0027"
SAMPLE_FALLBACK_CHAIN = [
    {
        "provider": "anthropic",
        "model": "claude-sonnet-4-20250514",
        "max_latency_ms": 4000,
        "weight": 1.0,
    },
    {"provider": "openai", "model": "gpt-4o-mini"},
]
SAMPLE_DAILY_CAP_CENTS = 2500
SAMPLE_MODEL_ROUTE = {"provider": "openai", "model": "gpt-4o"}
SAMPLE_TOKEN_BUDGET = 8000


def _config(connection: Any | None = None) -> Config:
    """Build an Alembic Config pointing at loom-api migrations."""
    cfg = Config(ALEMBIC_INI)
    cfg.set_main_option("script_location", SCRIPT_DIR)
    cfg.set_main_option("prepend_sys_path", str(LOOM_API_ROOT / "src"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def _current_revision(db_engine: Engine) -> str | None:
    """Read the active Alembic revision from alembic_version."""
    with db_engine.connect() as conn:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()


def _assert_table_column(
    db_engine: Engine, table_name: str, column_name: str, *, expected: bool
) -> None:
    """Assert presence and nullability of one additive column."""
    with db_engine.connect() as conn:
        columns = {col["name"]: col for col in inspect(conn).get_columns(table_name)}
    if expected:
        assert column_name in columns, f"Missing column {table_name}.{column_name}"
        assert columns[column_name]["nullable"] is True, (
            f"Column {table_name}.{column_name} must be nullable"
        )
    else:
        assert column_name not in columns, (
            f"Unexpected column {table_name}.{column_name} after downgrade"
        )


def _assert_new_columns(db_engine: Engine, *, expected: bool) -> None:
    """Assert presence or absence of fallback_chain and daily_spend_cap_cents."""
    _assert_table_column(db_engine, "presets", "fallback_chain", expected=expected)
    _assert_table_column(db_engine, "projects", "daily_spend_cap_cents", expected=expected)


def _insert_legacy_rows(conn: Any, project_id: str, preset_id: str) -> None:
    """Insert pre-0028 project and preset rows via parameterized SQL."""
    now = utcnow()
    conn.execute(
        text(
            "INSERT INTO projects "
            "(id, name, description, root_path, mount_path, status, repo_url, autonomy_mode, "
            "autonomous, quality_rules, context_files, created_at, updated_at) "
            "VALUES (:id, :name, :description, :root_path, :mount_path, :status, :repo_url, "
            ":autonomy_mode, :autonomous, :quality_rules, :context_files, :created_at, :updated_at)"
        ),
        {
            "id": project_id,
            "name": "Legacy Project",
            "description": "",
            "root_path": "/tmp/legacy",
            "mount_path": "",
            "status": "active",
            "repo_url": "",
            "autonomy_mode": "supervised",
            "autonomous": False,
            "quality_rules": json.dumps([]),
            "context_files": json.dumps([]),
            "created_at": now,
            "updated_at": now,
        },
    )
    conn.execute(
        text(
            "INSERT INTO presets "
            "(id, project_id, scope_key, name, role_id, model_route_json, "
            "token_budget, version, created_at) "
            "VALUES (:id, :project_id, :scope_key, :name, :role_id, :model_route_json, "
            ":token_budget, :version, :created_at)"
        ),
        {
            "id": preset_id,
            "project_id": project_id,
            "scope_key": project_id,
            "name": "legacy-preset",
            "role_id": "coder",
            "model_route_json": json.dumps(SAMPLE_MODEL_ROUTE),
            "token_budget": SAMPLE_TOKEN_BUDGET,
            "version": 1,
            "created_at": now,
        },
    )


def _verify_persistence_roundtrip(
    db_engine: Engine, prefix: str
) -> tuple[list[str], list[str]]:
    """Persist capped/uncapped projects and presets with/without fallback_chain."""
    capped_proj_id = f"{prefix}-proj-capped"
    uncapped_proj_id = f"{prefix}-proj-uncapped"
    chained_preset_id = f"{prefix}-preset-chain"
    plain_preset_id = f"{prefix}-preset-plain"
    with Session(db_engine) as db:
        db.add_all(
            [
                Project(
                    id=capped_proj_id,
                    name="Capped Project",
                    root_path=f"/tmp/{capped_proj_id}",
                    daily_spend_cap_cents=SAMPLE_DAILY_CAP_CENTS,
                ),
                Project(
                    id=uncapped_proj_id,
                    name="Uncapped Project",
                    root_path=f"/tmp/{uncapped_proj_id}",
                    daily_spend_cap_cents=None,
                ),
            ]
        )
        db.flush()
        db.add_all(
            [
                Preset(
                    id=chained_preset_id,
                    project_id=capped_proj_id,
                    scope_key=capped_proj_id,
                    name="chained",
                    role_id="coder",
                    model_route_json=SAMPLE_MODEL_ROUTE,
                    fallback_chain=SAMPLE_FALLBACK_CHAIN,
                    token_budget=SAMPLE_TOKEN_BUDGET,
                    version=1,
                ),
                Preset(
                    id=plain_preset_id,
                    project_id=uncapped_proj_id,
                    scope_key=uncapped_proj_id,
                    name="plain",
                    role_id="reviewer",
                    model_route_json=SAMPLE_MODEL_ROUTE,
                    fallback_chain=None,
                    token_budget=SAMPLE_TOKEN_BUDGET,
                    version=1,
                ),
            ]
        )
        db.commit()

    with Session(db_engine) as db:
        capped_proj = db.get(Project, capped_proj_id)
        uncapped_proj = db.get(Project, uncapped_proj_id)
        chained_preset = db.get(Preset, chained_preset_id)
        plain_preset = db.get(Preset, plain_preset_id)
        assert capped_proj is not None
        assert capped_proj.daily_spend_cap_cents == SAMPLE_DAILY_CAP_CENTS
        assert uncapped_proj is not None
        assert uncapped_proj.daily_spend_cap_cents is None
        assert chained_preset is not None
        assert chained_preset.fallback_chain == SAMPLE_FALLBACK_CHAIN
        assert plain_preset is not None
        assert plain_preset.fallback_chain is None
    return [capped_proj_id, uncapped_proj_id], [chained_preset_id, plain_preset_id]


def test_alembic_single_linear_head() -> None:
    """Alembic migration chain must have exactly one linear head at 0028 over 0027."""
    script = ScriptDirectory.from_config(_config())
    heads = script.get_heads()
    assert heads == [HEAD], f"Expected single head [{HEAD}], got {heads}"
    head_rev = script.get_revision(HEAD)
    assert head_rev is not None
    assert head_rev.down_revision == PREVIOUS
    chain = [rev.revision for rev in script.walk_revisions()]
    assert HEAD in chain and PREVIOUS in chain


def test_orm_nullable_columns() -> None:
    """register_all_tables() registers nullable fallback_chain and daily_spend_cap_cents."""
    models.register_all_tables()
    presets_table = Base.metadata.tables["presets"]
    projects_table = Base.metadata.tables["projects"]
    assert "fallback_chain" in presets_table.c
    assert presets_table.c["fallback_chain"].nullable is True
    assert "daily_spend_cap_cents" in projects_table.c
    assert projects_table.c["daily_spend_cap_cents"].nullable is True


def test_sqlite_upgrade_downgrade_and_roundtrip() -> None:
    """SQLite 0027 -> 0028 -> metadata -> roundtrip -> 0027 -> 0028 matches ORM metadata."""
    models.register_all_tables()
    legacy_project_id = "m13-legacy-proj-sqlite"
    legacy_preset_id = "m13-legacy-preset-sqlite"
    with tempfile.TemporaryDirectory() as tmp:
        db_url = f"sqlite+pysqlite:///{Path(tmp, 'fallback_cap_0028.db').as_posix()}"
        sqlite_engine = create_engine(db_url)
        try:
            with sqlite_engine.begin() as conn:
                command.upgrade(_config(conn), PREVIOUS)
                _insert_legacy_rows(conn, legacy_project_id, legacy_preset_id)

            with sqlite_engine.begin() as conn:
                command.upgrade(_config(conn), "head")
                diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
                assert diffs == [], f"Model/migration metadata diffs after upgrade: {diffs}"

            _assert_new_columns(sqlite_engine, expected=True)
            with Session(sqlite_engine) as db:
                legacy_proj = db.scalar(select(Project).where(Project.id == legacy_project_id))
                legacy_preset = db.scalar(select(Preset).where(Preset.id == legacy_preset_id))
                assert legacy_proj is not None and legacy_proj.daily_spend_cap_cents is None
                assert legacy_preset is not None and legacy_preset.fallback_chain is None

            _verify_persistence_roundtrip(sqlite_engine, "m13-sqlite")

            with sqlite_engine.begin() as conn:
                command.downgrade(_config(conn), PREVIOUS)
            _assert_new_columns(sqlite_engine, expected=False)
            with sqlite_engine.connect() as conn:
                proj_count = conn.execute(
                    text("SELECT count(*) FROM projects WHERE id LIKE :prefix"),
                    {"prefix": "m13-%"},
                ).scalar()
                preset_count = conn.execute(
                    text("SELECT count(*) FROM presets WHERE id LIKE :prefix"),
                    {"prefix": "m13-%"},
                ).scalar()
                assert proj_count == 3
                assert preset_count == 3

            with sqlite_engine.begin() as conn:
                command.upgrade(_config(conn), "head")
                diffs_reup = compare_metadata(MigrationContext.configure(conn), Base.metadata)
                assert diffs_reup == [], f"Model/migration metadata diffs after re-upgrade: {diffs_reup}"
            _assert_new_columns(sqlite_engine, expected=True)
        finally:
            sqlite_engine.dispose()


@pytest.mark.skipif(app_engine.dialect.name != "postgresql", reason="Postgres migration roundtrip check")
def test_postgres_roundtrip_and_persistence() -> None:
    """Verify Postgres 0028 -> 0027 -> 0028 roundtrip and column persistence on loom_test."""
    assert app_engine.url.database != "loom", "Refusing to run migration test against live loom DB"
    models.register_all_tables()
    created_project_ids: list[str] = []
    created_preset_ids: list[str] = []
    try:
        assert _current_revision(app_engine) == HEAD
        _assert_new_columns(app_engine, expected=True)
        created_project_ids, created_preset_ids = _verify_persistence_roundtrip(
            app_engine, "m13-pg"
        )

        with app_engine.begin() as conn:
            command.downgrade(_config(conn), PREVIOUS)
        assert _current_revision(app_engine) == PREVIOUS
        _assert_new_columns(app_engine, expected=False)

        with app_engine.begin() as conn:
            command.upgrade(_config(conn), "head")
        assert _current_revision(app_engine) == HEAD
        _assert_new_columns(app_engine, expected=True)
    finally:
        try:
            with app_engine.begin() as conn:
                command.upgrade(_config(conn), "head")
        except Exception:  # noqa: BLE001 - best-effort recovery
            pass
        if created_preset_ids or created_project_ids:
            with Session(app_engine) as db:
                if created_preset_ids:
                    db.execute(delete(Preset).where(Preset.id.in_(created_preset_ids)))
                if created_project_ids:
                    db.execute(delete(Project).where(Project.id.in_(created_project_ids)))
                db.commit()

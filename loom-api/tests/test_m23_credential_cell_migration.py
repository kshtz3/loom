"""Tests for Alembic migration 0027 (Credential cell limits and role ACLs)."""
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
from models.credential import Credential

LOOM_API_ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_INI = str(LOOM_API_ROOT / "alembic.ini")
SCRIPT_DIR = str(LOOM_API_ROOT / "migrations")
HEAD = "0027"
PREVIOUS = "0026"
NEW_COLUMNS = ("rpm_limit", "tpm_limit", "daily_cost_micro", "allowed_roles")
SAMPLE_ROLES = ["orchestrator", "coder", "reviewer"]
SAMPLE_RPM = 120
SAMPLE_TPM = 5_000_000_000
SAMPLE_DAILY_COST_MICRO = 2_500_000_000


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


def _assert_cell_columns(db_engine: Engine, *, expected: bool) -> None:
    """Assert presence and nullability of the four credential cell limit columns."""
    with db_engine.connect() as conn:
        columns = {col["name"]: col for col in inspect(conn).get_columns("credentials")}
    for col_name in NEW_COLUMNS:
        if expected:
            assert col_name in columns, f"Missing column {col_name}"
            assert columns[col_name]["nullable"] is True, f"Column {col_name} must be nullable"
        else:
            assert col_name not in columns, f"Unexpected column {col_name} after downgrade"


def _verify_cell_limits_roundtrip(db_engine: Engine, prefix: str) -> list[str]:
    """Insert capped and uncapped credentials, reload from DB, and return created IDs."""
    capped_id = f"{prefix}-capped"
    uncapped_id = f"{prefix}-uncapped"
    with Session(db_engine) as db:
        capped = Credential(
            id=capped_id,
            provider="openai",
            encrypted_secret="enc:fake-ciphertext-capped",
            masked_display="****1111",
            rpm_limit=SAMPLE_RPM,
            tpm_limit=SAMPLE_TPM,
            daily_cost_micro=SAMPLE_DAILY_COST_MICRO,
            allowed_roles=SAMPLE_ROLES,
        )
        uncapped = Credential(
            id=uncapped_id,
            provider="anthropic",
            encrypted_secret="enc:fake-ciphertext-uncapped",
            masked_display="****2222",
            rpm_limit=None,
            tpm_limit=None,
            daily_cost_micro=None,
            allowed_roles=None,
        )
        db.add_all([capped, uncapped])
        db.commit()

    with Session(db_engine) as db:
        reloaded_capped = db.get(Credential, capped_id)
        reloaded_uncapped = db.get(Credential, uncapped_id)
        assert reloaded_capped is not None
        assert reloaded_capped.rpm_limit == SAMPLE_RPM
        assert reloaded_capped.tpm_limit == SAMPLE_TPM
        assert reloaded_capped.daily_cost_micro == SAMPLE_DAILY_COST_MICRO
        assert reloaded_capped.allowed_roles == SAMPLE_ROLES
        assert reloaded_uncapped is not None
        assert reloaded_uncapped.rpm_limit is None
        assert reloaded_uncapped.tpm_limit is None
        assert reloaded_uncapped.daily_cost_micro is None
        assert reloaded_uncapped.allowed_roles is None
    return [capped_id, uncapped_id]


def test_alembic_single_linear_head() -> None:
    """Alembic migration chain must have one linear head containing 0027 over 0026."""
    script = ScriptDirectory.from_config(_config())
    heads = script.get_heads()
    assert len(heads) == 1, f"Expected single linear head, got {heads}"
    rev = script.get_revision(HEAD)
    assert rev is not None
    assert rev.down_revision == PREVIOUS
    chain = [item.revision for item in script.walk_revisions()]
    assert HEAD in chain and PREVIOUS in chain


def test_credential_orm_cell_limit_columns() -> None:
    """register_all_tables() registers the four nullable cell limit columns on credentials."""
    models.register_all_tables()
    table = Base.metadata.tables["credentials"]
    for col_name in NEW_COLUMNS:
        assert col_name in table.c, f"Missing ORM column {col_name}"
        assert table.c[col_name].nullable is True


def test_sqlite_upgrade_downgrade_and_cell_limits_roundtrip() -> None:
    """SQLite 0026 -> 0027 -> metadata -> roundtrip -> 0026 -> 0027 matches ORM metadata."""
    models.register_all_tables()
    legacy_id = "cred-legacy-sqlite"
    with tempfile.TemporaryDirectory() as tmp:
        db_url = f"sqlite+pysqlite:///{Path(tmp, 'cred_cell_0027.db').as_posix()}"
        sqlite_engine = create_engine(db_url)
        try:
            with sqlite_engine.begin() as conn:
                command.upgrade(_config(conn), PREVIOUS)
                conn.execute(
                    text(
                        "INSERT INTO credentials "
                        "(id, provider, encrypted_secret, masked_display, created_at) "
                        "VALUES (:id, :provider, :encrypted_secret, :masked_display, :created_at)"
                    ),
                    {
                        "id": legacy_id,
                        "provider": "openai",
                        "encrypted_secret": "enc:fake-ciphertext-legacy",
                        "masked_display": "****0000",
                        "created_at": utcnow(),
                    },
                )

            with sqlite_engine.begin() as conn:
                command.upgrade(_config(conn), "head")
                diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
                assert diffs == [], f"Model/migration metadata diffs after upgrade: {diffs}"

            _assert_cell_columns(sqlite_engine, expected=True)
            with Session(sqlite_engine) as db:
                legacy = db.scalar(select(Credential).where(Credential.id == legacy_id))
                assert legacy is not None
                for col_name in NEW_COLUMNS:
                    assert getattr(legacy, col_name) is None

            _verify_cell_limits_roundtrip(sqlite_engine, "cred-cell-sqlite")

            with sqlite_engine.begin() as conn:
                command.downgrade(_config(conn), PREVIOUS)
            _assert_cell_columns(sqlite_engine, expected=False)
            with sqlite_engine.connect() as conn:
                count = conn.execute(
                    text("SELECT count(*) FROM credentials WHERE id LIKE :prefix"),
                    {"prefix": "cred-%"},
                ).scalar()
                assert count == 3

            with sqlite_engine.begin() as conn:
                command.upgrade(_config(conn), "head")
                diffs_reup = compare_metadata(MigrationContext.configure(conn), Base.metadata)
                assert diffs_reup == [], f"Model/migration metadata diffs after re-upgrade: {diffs_reup}"
            _assert_cell_columns(sqlite_engine, expected=True)
        finally:
            sqlite_engine.dispose()


@pytest.mark.skipif(app_engine.dialect.name != "postgresql", reason="Postgres migration roundtrip check")
def test_postgres_roundtrip_and_cell_limits_persistence() -> None:
    """Verify Postgres 0027 -> 0026 -> 0027 roundtrip and column persistence on loom_test."""
    assert app_engine.url.database != "loom", "Refusing to run migration test against live loom DB"
    models.register_all_tables()
    created_ids: list[str] = []
    try:
        original_rev = _current_revision(app_engine)
        assert original_rev is not None
        _assert_cell_columns(app_engine, expected=True)
        created_ids = _verify_cell_limits_roundtrip(app_engine, "cred-cell-pg")

        with app_engine.begin() as conn:
            command.downgrade(_config(conn), PREVIOUS)
        assert _current_revision(app_engine) == PREVIOUS
        _assert_cell_columns(app_engine, expected=False)

        with app_engine.begin() as conn:
            command.upgrade(_config(conn), HEAD)
        assert _current_revision(app_engine) == HEAD
        _assert_cell_columns(app_engine, expected=True)

        with app_engine.begin() as conn:
            command.upgrade(_config(conn), "head")
        assert _current_revision(app_engine) == original_rev
    finally:
        try:
            with app_engine.begin() as conn:
                command.upgrade(_config(conn), "head")
        except Exception:  # noqa: BLE001 - best-effort recovery
            pass
        if created_ids:
            with Session(app_engine) as db:
                db.execute(delete(Credential).where(Credential.id.in_(created_ids)))
                db.commit()

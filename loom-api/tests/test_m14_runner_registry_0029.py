"""Tests for migration 0029 and persisted multi-node runner federation registry."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, inspect

from lib import db as db_mod
from main import app
from models.identity import User
from models.run import Runner
from rbac import accounts
from routers import federation as fed_router

API_DIR = Path(__file__).resolve().parents[1]
TEST_PASSWORD = "correct-horse-battery"


def _alembic_config(connection: Any | None = None) -> Config:
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "migrations"))
    cfg.set_main_option("prepend_sys_path", str(API_DIR / "src"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def test_migration_0029_single_linear_head_and_roundtrip(tmp_path: Path) -> None:
    """Migration 0029 extends runners cleanly and supports downgrade/upgrade."""
    db_file = tmp_path / "m14_0029.sqlite"
    url = f"sqlite:///{db_file.as_posix()}"
    script = ScriptDirectory.from_config(_alembic_config())
    heads = script.get_heads()
    assert len(heads) == 1
    assert script.get_revision("0029").down_revision == "0028"

    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            cfg = _alembic_config(conn)
            command.upgrade(cfg, "0029")
            cols = {c["name"] for c in inspect(conn).get_columns("runners")}
            assert {"arch", "gpu", "tags", "status", "cpu_percent", "memory_percent"}.issubset(cols)

            command.downgrade(cfg, "0028")
            cols_after = {c["name"] for c in inspect(conn).get_columns("runners")}
            assert "cpu_percent" not in cols_after
            assert "arch" not in cols_after

            command.upgrade(cfg, "0029")
    finally:
        engine.dispose()


def _setup_admin_node() -> tuple[TestClient, dict[str, str], str, str]:
    prefix = f"rn{uuid4().hex[:6]}"
    node_id = f"{prefix}-gpu-1"
    email = f"{prefix}-admin@example.com"
    fed_router.get_registry()._nodes.clear()
    client = TestClient(app)
    with db_mod.SessionLocal() as session:
        accounts.create_user(session, email=email, password=TEST_PASSWORD, role="admin")
    tok = client.post("/api/auth/login", json={"email": email, "password": TEST_PASSWORD}).json()
    return client, {"Authorization": f"Bearer {tok['access_token']}"}, node_id, email


def _cleanup_admin_node(node_id: str, email: str) -> None:
    fed_router.get_registry()._nodes.clear()
    with db_mod.SessionLocal() as session:
        row = session.get(Runner, node_id)
        if row is not None:
            session.delete(row)
        session.execute(delete(User).where(User.email == email))
        session.commit()


def test_runner_heartbeat_drain_uncordon_persists_across_registry_reset() -> None:
    """Persisted runner state survives clearing the in-memory federation registry."""
    client, headers, node_id, email = _setup_admin_node()
    try:
        hb = client.post(
            "/api/runners/heartbeat",
            headers=headers,
            json={
                "node_id": node_id,
                "hostname": "gpu-box",
                "arch": "x86_64",
                "gpu": True,
                "tags": ["cuda", "linux"],
                "max_sandboxes": 8,
                "active_sandboxes": 2,
                "cpu_percent": 41,
                "memory_percent": 63,
                "cline_version": "3.0.0",
            },
        )
        assert hb.status_code == 200, hb.text
        assert hb.json()["cpu_percent"] == 41
        assert hb.json()["status"] == "ready"

        assert client.post(f"/api/runners/{node_id}/drain", headers=headers).json()["status"] == "draining"
        fed_router.get_registry()._nodes.clear()

        hb2 = client.post(
            "/api/runners/heartbeat",
            headers=headers,
            json={
                "node_id": node_id, "arch": "x86_64", "gpu": True, "tags": ["cuda"],
                "max_sandboxes": 8, "active_sandboxes": 1, "cpu_percent": 22, "memory_percent": 50,
            },
        )
        assert hb2.status_code == 200 and hb2.json()["status"] == "draining"

        fed_router.get_registry()._nodes.clear()
        fleet = client.get("/api/runners/fleet?gpu=true&status=draining", headers=headers)
        assert fleet.status_code == 200
        match = next(n for n in fleet.json()["nodes"] if n["node_id"] == node_id)
        assert match["cpu_percent"] == 22 and match["memory_percent"] == 50

        assert client.post(f"/api/runners/{node_id}/uncordon", headers=headers).json()["status"] == "ready"
    finally:
        _cleanup_admin_node(node_id, email)

"""Integration tests for M17 autonomy mode transitions and kill switch gating (18.1, 18.3)."""
from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete

from lib.db import SessionLocal
from main import app
from models.identity import User
from models.project import Project
from rbac import accounts

PASSWORD = "correct-horse-battery"
MODES = ("manual", "assisted", "supervised_autonomous", "autonomous_within_policy")


def test_autonomy_mode_transitions_and_validation() -> None:
    """PATCH /api/projects/{id}/autonomy-mode accepts all 4 valid modes and rejects invalid ones."""
    prefix = f"m17{uuid4().hex[:6]}"
    proj_id = f"{prefix}-proj"
    email = f"{prefix}-admin@example.com"
    client = TestClient(app)

    with SessionLocal() as db:
        accounts.create_user(db, email=email, password=PASSWORD, role="admin")
    tok = client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()
    headers = {"Authorization": f"Bearer {tok['access_token']}"}

    try:
        created = client.post(
            "/api/projects",
            json={"id": proj_id, "name": "M17 Test", "root_path": f"/tmp/{proj_id}"},
            headers=headers,
        )
        assert created.status_code == 201, created.text

        for mode in MODES:
            res = client.patch(
                f"/api/projects/{proj_id}/autonomy-mode",
                json={"autonomy_mode": mode},
                headers=headers,
            )
            assert res.status_code == 200, f"{mode}: {res.text}"
            assert res.json().get("autonomy_mode") == mode

        bad = client.patch(
            f"/api/projects/{proj_id}/autonomy-mode",
            json={"autonomy_mode": "yolo_unlimited"},
            headers=headers,
        )
        assert bad.status_code in {400, 422}
    finally:
        with SessionLocal() as db:
            db.execute(delete(Project).where(Project.id == proj_id))
            db.execute(delete(User).where(User.email == email))
            db.commit()


def test_project_kill_switch_activate_and_release() -> None:
    """Project-scoped kill switch activates and releases cleanly without stranding platform state."""
    prefix = f"ks{uuid4().hex[:6]}"
    proj_id = f"{prefix}-proj"
    email = f"{prefix}-admin@example.com"
    client = TestClient(app)

    with SessionLocal() as db:
        accounts.create_user(db, email=email, password=PASSWORD, role="admin")
    tok = client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()
    headers = {"Authorization": f"Bearer {tok['access_token']}"}

    try:
        created = client.post(
            "/api/projects",
            json={"id": proj_id, "name": "KS Test", "root_path": f"/tmp/{proj_id}"},
            headers=headers,
        )
        assert created.status_code == 201, created.text

        act = client.post(
            "/api/system/kill-switch/activate",
            json={"scope": "project", "scope_id": proj_id, "mode": "stop", "reason": "m17 test"},
            headers=headers,
        )
        assert act.status_code in {200, 201}, act.text

        status_res = client.get("/api/system/kill-switch", headers=headers)
        assert status_res.status_code == 200, status_res.text

        rel = client.post(
            "/api/system/kill-switch/release",
            json={"scope": "project", "scope_id": proj_id},
            headers=headers,
        )
        assert rel.status_code in {200, 201, 204}, rel.text
    finally:
        with SessionLocal() as db:
            db.execute(delete(Project).where(Project.id == proj_id))
            db.execute(delete(User).where(User.email == email))
            db.commit()

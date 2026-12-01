"""Tests for /api/mcp-keys CRUD, verification, hashing, revocation, and RBAC."""
from datetime import timedelta
import hashlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from config import settings
from lib.db import SessionLocal
from lib.timeutil import utcnow
from main import app
from models.audit_log import AuditLog
from models.identity import User
from models.mcp_api_key import McpApiKey
from rbac import accounts

PASSWORD = "correct-horse-battery"
KEY_PREFIX_NAME = "test-mcp-key-"


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(delete(McpApiKey))
    session.execute(delete(User).where(User.email.like("mcpkey-%")))
    session.commit()
    yield session
    session.execute(delete(McpApiKey))
    session.execute(delete(User).where(User.email.like("mcpkey-%")))
    session.commit()
    session.close()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _bearer(client: TestClient, db, email: str, role: str) -> dict[str, str]:
    accounts.create_user(db, email=email, password=PASSWORD, role=role)
    reply = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert reply.status_code == 200, reply.text
    return {"Authorization": "Bearer " + reply.json()["access_token"]}


def test_create_list_verify_and_revoke_mcp_key(db, client: TestClient) -> None:
    """Creating a key returns plaintext once, stores SHA-256 hash, verifies, and revokes cleanly."""
    headers = _bearer(client, db, "mcpkey-admin@example.test", "admin")
    expires = (utcnow() + timedelta(days=7)).isoformat()
    created = client.post(
        "/api/mcp-keys",
        headers=headers,
        json={
            "name": f"{KEY_PREFIX_NAME}ci-runner",
            "project_ids": ["proj-a", "proj-b", "proj-a"],
            "allowed_tools": ["ready_tasks", "git_status"],
            "rate_limit": 120,
            "expires_at": expires,
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    token = body["token"]
    assert token.startswith("loom_mcp_")
    assert token.startswith(body["prefix"])
    assert body["project_ids"] == ["proj-a", "proj-b"]
    assert body["allowed_tools"] == ["ready_tasks", "git_status"]
    assert body["rate_limit"] == 120
    assert body["active"] is True
    assert body["revoked_at"] is None

    db.expire_all()
    row = db.get(McpApiKey, body["id"])
    assert row is not None
    expected_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert row.key_hash == expected_hash
    assert row.key_hash != token

    listed = client.get("/api/mcp-keys", headers=headers)
    assert listed.status_code == 200
    items = listed.json()
    assert len(items) == 1
    assert "token" not in items[0]
    assert "key_hash" not in items[0]
    assert items[0]["id"] == body["id"]
    assert items[0]["prefix"] == body["prefix"]

    verified = client.post(
        "/api/mcp-keys/verify",
        headers={"x-loom-token": settings.api_token},
        json={"token": token},
    )
    assert verified.status_code == 200
    v_body = verified.json()
    assert v_body["valid"] is True
    assert v_body["key_id"] == body["id"]
    assert v_body["project_ids"] == ["proj-a", "proj-b"]
    assert v_body["allowed_tools"] == ["ready_tasks", "git_status"]
    assert v_body["rate_limit"] == 120

    revoked = client.delete(f"/api/mcp-keys/{body['id']}", headers=headers)
    assert revoked.status_code == 200
    assert revoked.json()["active"] is False
    assert revoked.json()["revoked_at"] is not None

    verified_after = client.post(
        "/api/mcp-keys/verify",
        headers={"x-loom-token": settings.api_token},
        json={"token": token},
    )
    assert verified_after.status_code == 200
    assert verified_after.json()["valid"] is False
    assert verified_after.json()["reason"] == "revoked"

    actions = list(db.scalars(select(AuditLog.action).where(AuditLog.target == body["id"])))
    assert "mcp_key.create" in actions
    assert "mcp_key.revoke" in actions


def test_expired_and_invalid_mcp_keys_are_rejected(db, client: TestClient) -> None:
    """Expired, unknown, or malformed MCP keys fail verification and past expiry fails creation."""
    headers = _bearer(client, db, "mcpkey-owner@example.test", "owner")
    past = (utcnow() - timedelta(minutes=5)).isoformat()
    bad_create = client.post(
        "/api/mcp-keys",
        headers=headers,
        json={"name": "expired-create", "expires_at": past},
    )
    assert bad_create.status_code == 422

    expired_token = "loom_mcp_mcpk_expired01_secretvalue"
    db.add(
        McpApiKey(
            id="mcpk_expired01",
            name="already-expired",
            key_hash=hashlib.sha256(expired_token.encode("utf-8")).hexdigest(),
            project_ids=["proj-a"],
            allowed_tools=["ready_tasks"],
            rate_limit=30,
            expires_at=utcnow() - timedelta(minutes=1),
        )
    )
    db.commit()

    svc = {"x-loom-token": settings.api_token}
    exp_res = client.post("/api/mcp-keys/verify", headers=svc, json={"token": expired_token})
    assert exp_res.status_code == 200
    assert exp_res.json() == {"valid": False, "reason": "expired", "key_id": None, "name": None,
                              "prefix": None, "project_ids": [], "allowed_tools": [],
                              "rate_limit": None, "expires_at": None}

    bad_fmt = client.post("/api/mcp-keys/verify", headers=svc, json={"token": "not-a-loom-key"})
    assert bad_fmt.status_code == 200
    assert bad_fmt.json()["valid"] is False
    assert bad_fmt.json()["reason"] == "invalid_format"

    unknown = client.post("/api/mcp-keys/verify", headers=svc, json={"token": "loom_mcp_unknown_xyz"})
    assert unknown.status_code == 200
    assert unknown.json()["valid"] is False
    assert unknown.json()["reason"] == "invalid_key"

    missing_del = client.delete("/api/mcp-keys/mcpk_missing", headers=headers)
    assert missing_del.status_code == 404


def test_mcp_keys_rbac_enforcement(db, client: TestClient) -> None:
    """Unauthenticated requests get 401 and non-admin users get 403 on all /api/mcp-keys routes."""
    assert client.get("/api/mcp-keys").status_code == 401
    assert client.post("/api/mcp-keys", json={"name": "k"}).status_code == 401
    assert client.delete("/api/mcp-keys/mcpk_1").status_code == 401
    assert client.post("/api/mcp-keys/verify", json={"token": "loom_mcp_x"}).status_code == 401

    maint_headers = _bearer(client, db, "mcpkey-maint@example.test", "maintainer")
    assert client.get("/api/mcp-keys", headers=maint_headers).status_code == 403
    assert client.post("/api/mcp-keys", headers=maint_headers, json={"name": "k"}).status_code == 403
    assert client.delete("/api/mcp-keys/mcpk_1", headers=maint_headers).status_code == 403
    assert client.post("/api/mcp-keys/verify", headers=maint_headers, json={"token": "loom_mcp_x"}).status_code == 403

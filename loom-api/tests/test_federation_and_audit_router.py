"""Unit tests for runner federation and signed audit export router endpoints."""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from config import settings
from lib.db import SessionLocal
from main import app
from models.audit_log import AuditLog
from models.identity import User
from rbac import accounts
from routers import federation as federation_router
from scheduler.federation import RunnerNode
from services import audit

PASSWORD = "correct-horse-battery"


@pytest.fixture
def db():
    """Provide a clean DB session and remove only test users created by this suite."""
    session = SessionLocal()
    session.execute(delete(User).where(User.email.like("fed-router-%")))
    session.commit()
    yield session
    session.execute(delete(User).where(User.email.like("fed-router-%")))
    session.commit()
    session.close()


@pytest.fixture(autouse=True)
def reset_federation_registry():
    """Isolate the in-memory FederationRegistry across tests."""
    registry = federation_router.get_registry()
    snapshot = dict(registry._nodes)
    registry._nodes.clear()
    try:
        yield registry
    finally:
        registry._nodes.clear()
        registry._nodes.update(snapshot)


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _bearer(client: TestClient, db, email: str, role: str) -> dict[str, str]:
    accounts.create_user(db, email=email, password=PASSWORD, role=role)
    reply = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert reply.status_code == 200, reply.text
    return {"Authorization": "Bearer " + reply.json()["access_token"]}


def test_fleet_endpoint_lists_nodes_capabilities_and_filters(
    db, client: TestClient, reset_federation_registry
) -> None:
    """GET /api/runners/fleet returns registered nodes, capabilities, health, and filters."""
    unauth = client.get("/api/runners/fleet")
    assert unauth.status_code == 401

    viewer_headers = _bearer(client, db, f"fed-router-v-{uuid.uuid4().hex[:6]}@example.test", "viewer")

    empty = client.get("/api/runners/fleet", headers=viewer_headers)
    assert empty.status_code == 200, empty.text
    assert empty.json() == {
        "total_nodes": 0,
        "ready_nodes": 0,
        "draining_nodes": 0,
        "offline_nodes": 0,
        "total_capacity": 0,
        "active_sandboxes": 0,
        "nodes": [],
    }

    reset_federation_registry.register_node(
        RunnerNode(
            node_id="node-gpu-1",
            arch="x86_64",
            gpu=True,
            tags={"cuda", "nvme"},
            max_sandboxes=8,
            active_sandboxes=2,
            status="ready",
        )
    )
    reset_federation_registry.register_node(
        RunnerNode(
            node_id="node-arm-0",
            arch="arm64",
            gpu=False,
            tags={"edge"},
            max_sandboxes=0,
            active_sandboxes=0,
            status="offline",
        )
    )

    resp = client.get("/api/runners/fleet", headers=viewer_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total_nodes"] == 2
    assert body["ready_nodes"] == 1
    assert body["draining_nodes"] == 0
    assert body["offline_nodes"] == 1
    assert body["total_capacity"] == 8
    assert body["active_sandboxes"] == 2

    by_id = {item["node_id"]: item for item in body["nodes"]}
    gpu_node = by_id["node-gpu-1"]
    assert gpu_node["arch"] == "x86_64"
    assert gpu_node["gpu"] is True
    assert gpu_node["tags"] == ["cuda", "nvme"]
    assert gpu_node["healthy"] is True
    assert gpu_node["has_capacity"] is True
    assert gpu_node["load_ratio"] == 0.25

    arm_node = by_id["node-arm-0"]
    assert arm_node["healthy"] is False
    assert arm_node["has_capacity"] is False
    assert arm_node["load_ratio"] is None

    filtered = client.get(
        "/api/runners/fleet",
        params={"arch": "x86_64", "gpu": "true", "status": "ready", "tag": "cuda"},
        headers=viewer_headers,
    )
    assert filtered.status_code == 200, filtered.text
    assert [n["node_id"] for n in filtered.json()["nodes"]] == ["node-gpu-1"]


def test_drain_and_uncordon_toggle_node_status_and_enforce_rbac(
    db, client: TestClient, reset_federation_registry
) -> None:
    """POST /api/runners/{node_id}/drain and /uncordon toggle drain mode and write audit entries."""
    node_id = f"node-{uuid.uuid4().hex[:6]}"
    reset_federation_registry.register_node(node_id=node_id, arch="x86_64", max_sandboxes=4)

    viewer_headers = _bearer(client, db, f"fed-router-viewer-{uuid.uuid4().hex[:6]}@example.test", "viewer")
    maintainer_headers = _bearer(
        client, db, f"fed-router-maint-{uuid.uuid4().hex[:6]}@example.test", "maintainer"
    )

    forbidden = client.post(f"/api/runners/{node_id}/drain", headers=viewer_headers)
    assert forbidden.status_code == 403

    missing = client.post("/api/runners/does-not-exist/drain", headers=maintainer_headers)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    drained = client.post(f"/api/runners/{node_id}/drain", headers=maintainer_headers)
    assert drained.status_code == 200, drained.text
    assert drained.json()["status"] == "draining"
    assert drained.json()["healthy"] is False

    fleet_mid = client.get("/api/runners/fleet", headers=viewer_headers)
    assert fleet_mid.status_code == 200
    assert fleet_mid.json()["draining_nodes"] == 1
    assert fleet_mid.json()["ready_nodes"] == 0

    restored = client.post(f"/api/runners/{node_id}/uncordon", headers=maintainer_headers)
    assert restored.status_code == 200, restored.text
    assert restored.json()["status"] == "ready"
    assert restored.json()["healthy"] is True

    missing_uncordon = client.post("/api/runners/does-not-exist/uncordon", headers=maintainer_headers)
    assert missing_uncordon.status_code == 404

    actions = list(db.scalars(select(AuditLog.action).where(AuditLog.target == node_id)))
    assert "runner.drain" in actions
    assert "runner.uncordon" in actions


def test_post_audit_export_rbac_and_validation(db, client: TestClient) -> None:
    """POST /api/audit/export enforces admin RBAC and rejects unsupported formats."""
    project_id = f"proj-exp-rbac-{uuid.uuid4().hex[:8]}"
    maintainer_headers = _bearer(
        client, db, f"fed-router-exp-m-{uuid.uuid4().hex[:6]}@example.test", "maintainer"
    )
    admin_headers = _bearer(
        client, db, f"fed-router-exp-a-{uuid.uuid4().hex[:6]}@example.test", "admin"
    )

    assert client.post("/api/audit/export", json={"project_id": project_id}).status_code == 401
    assert (
        client.post("/api/audit/export", headers=maintainer_headers, json={"project_id": project_id}).status_code
        == 403
    )

    bad_fmt = client.post(
        "/api/audit/export",
        headers=admin_headers,
        json={"format": "xml", "project_id": project_id},
    )
    assert bad_fmt.status_code == 422


def test_post_audit_export_signed_jsonl_and_csv_evidence_bundle(
    db, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /api/audit/export generates deterministic signed JSONL/CSV audit + evidence bundles."""
    project_id = f"proj-exp-{uuid.uuid4().hex[:8]}"
    audit.record("test.export.one", actor_user_id="user-alpha", project_id=project_id, target="t-1")
    audit.record("test.export.two", actor_user_id="user-beta", project_id=project_id, target="t-2")

    signing_secret = "unit-test-signing-key-32-bytes-minimum"
    monkeypatch.setattr(settings, "signing_key", signing_secret)
    signed_admin_headers = _bearer(
        client, db, f"fed-router-exp-s-{uuid.uuid4().hex[:6]}@example.test", "admin"
    )

    jsonl_resp = client.post(
        "/api/audit/export",
        headers=signed_admin_headers,
        json={"format": "jsonl", "project_id": project_id},
    )
    assert jsonl_resp.status_code == 200, jsonl_resp.text
    jsonl_body = jsonl_resp.json()
    expected_sha = hashlib.sha256(jsonl_body["content"].encode("utf-8")).hexdigest()
    expected_hmac = hmac.new(
        signing_secret.encode("utf-8"),
        expected_sha.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()

    assert jsonl_body["format"] == "jsonl"
    assert jsonl_body["record_count"] == 2
    assert jsonl_body["sha256"] == expected_sha
    assert jsonl_body["signed"] is True
    assert jsonl_body["hmac_sha256"] == expected_hmac
    assert jsonl_body["manifest"] == {"sha256": expected_sha, "record_count": 2, "format": "jsonl"}
    assert jsonl_body["evidence"]["sha256"] == expected_sha
    assert jsonl_body["evidence"]["hmac_sha256"] == expected_hmac
    assert jsonl_body["evidence"]["signed"] is True
    assert jsonl_body["evidence"]["filters"]["project_id"] == project_id

    lines = [json.loads(line) for line in jsonl_body["content"].strip().splitlines()]
    assert [row["action"] for row in lines] == ["test.export.one", "test.export.two"]

    monkeypatch.setattr(settings, "signing_key", "")
    unsigned_admin_headers = _bearer(
        client, db, f"fed-router-exp-u-{uuid.uuid4().hex[:6]}@example.test", "admin"
    )
    csv_resp = client.post(
        "/api/audit/export",
        headers=unsigned_admin_headers,
        json={"format": "csv", "project_id": project_id, "actor": "user-beta"},
    )
    assert csv_resp.status_code == 200, csv_resp.text
    csv_body = csv_resp.json()
    assert csv_body["format"] == "csv"
    assert csv_body["record_count"] == 1
    assert csv_body["signed"] is False
    assert csv_body["hmac_sha256"] is None
    assert csv_body["sha256"] == hashlib.sha256(csv_body["content"].encode("utf-8")).hexdigest()

    csv_rows = list(csv.DictReader(io.StringIO(csv_body["content"])))
    assert len(csv_rows) == 1
    assert csv_rows[0]["action"] == "test.export.two"
    assert csv_rows[0]["actor_user_id"] == "user-beta"

    export_actions = list(
        db.scalars(
            select(AuditLog.action).where(
                AuditLog.project_id == project_id,
                AuditLog.action == "audit.export",
            )
        )
    )
    assert len(export_actions) == 2

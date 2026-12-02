"""Route and unit tests for GET /api/projects/browse-workspaces and workspace_json import."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from lib.db import SessionLocal
from main import app
from models.project import Project
from rbac import accounts

PASSWORD = "correct-horse-battery"
TABLES = "projects, agents, settings, users, events"


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.commit()
    yield session
    session.rollback()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.commit()
    session.close()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _admin_headers(db, client: TestClient) -> dict[str, str]:
    accounts.create_user(db, email="browse-admin@example.com", password=PASSWORD, role="admin")
    reply = client.post("/api/auth/login", json={"email": "browse-admin@example.com", "password": PASSWORD})
    assert reply.status_code == 200, reply.text
    return {"Authorization": "Bearer " + reply.json()["access_token"]}


def test_browse_workspaces_discovers_files_up_to_depth_2_and_project_dirs(
    db,
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = _admin_headers(db, client)

    # Depth 1 valid .code-workspace
    root_ws = tmp_path / "platform.code-workspace"
    root_ws.write_text('{"folders": [{"path": "./svc-a"}, {"path": "./svc-b"}]}', encoding="utf-8")

    # Depth 2 valid .code-workspace inside a project dir
    svc_a = tmp_path / "svc-a"
    svc_a.mkdir()
    (svc_a / ".git").mkdir()
    nested_ws = svc_a / "sub.code-workspace"
    nested_ws.write_text('{"folders": [{"path": "."}]}', encoding="utf-8")

    # Depth 2 malformed .code-workspace should not fail the endpoint
    svc_b = tmp_path / "svc-b"
    svc_b.mkdir()
    (svc_b / "pyproject.toml").write_text("[project]\nname = 'svc-b'\n", encoding="utf-8")
    bad_ws = svc_b / "broken.code-workspace"
    bad_ws.write_text("{not valid json", encoding="utf-8")

    # Depth 3 .code-workspace must NOT be scanned
    deep_dir = svc_a / "nested"
    deep_dir.mkdir()
    (deep_dir / "too-deep.code-workspace").write_text('{"folders": [{"path": "."}]}', encoding="utf-8")

    # Non-project directory, hidden directory, and ignored directory under cwd must be skipped
    (tmp_path / "scratch-notes").mkdir()
    (tmp_path / ".hidden-repo" / ".git").mkdir(parents=True)
    (tmp_path / "node_modules" / "pkg").mkdir(parents=True)
    (tmp_path / "node_modules" / "pkg" / "ignored.code-workspace").write_text(
        '{"folders": [{"path": "."}]}', encoding="utf-8"
    )

    monkeypatch.chdir(tmp_path)
    res = client.get("/api/projects/browse-workspaces", headers=headers)
    assert res.status_code == 200, res.text
    payload = res.json()
    assert "workspaces" in payload

    by_path = {item["path"]: item for item in payload["workspaces"]}
    assert str(root_ws.resolve()) in by_path
    assert by_path[str(root_ws.resolve())] == {
        "name": "platform",
        "path": str(root_ws.resolve()),
        "kind": "code-workspace",
        "folders_count": 2,
    }

    assert str(nested_ws.resolve()) in by_path
    assert by_path[str(nested_ws.resolve())]["folders_count"] == 1
    assert by_path[str(nested_ws.resolve())]["kind"] == "code-workspace"

    assert str(bad_ws.resolve()) in by_path
    assert by_path[str(bad_ws.resolve())]["folders_count"] == 0

    assert str((deep_dir / "too-deep.code-workspace").resolve()) not in by_path
    assert str((tmp_path / "node_modules" / "pkg" / "ignored.code-workspace").resolve()) not in by_path

    assert str(svc_a.resolve()) in by_path
    assert by_path[str(svc_a.resolve())] == {
        "name": "svc-a",
        "path": str(svc_a.resolve()),
        "kind": "directory",
        "folders_count": 1,
    }
    assert str(svc_b.resolve()) in by_path
    assert by_path[str(svc_b.resolve())]["kind"] == "directory"

    assert str((tmp_path / "scratch-notes").resolve()) not in by_path
    assert str((tmp_path / ".hidden-repo").resolve()) not in by_path


def test_import_workspace_with_workspace_json_dict_and_idempotency(
    db,
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = _admin_headers(db, client)
    (tmp_path / "alpha-service").mkdir()
    (tmp_path / "beta-service").mkdir()
    monkeypatch.chdir(tmp_path)

    body = {
        "workspace_json": {
            "folders": [
                {"path": "./alpha-service", "name": "Alpha Service"},
                {"path": str(tmp_path / "beta-service")},
            ],
            "settings": {"editor.tabSize": 2},
        }
    }
    first = client.post("/api/projects/import-workspace", json=body, headers=headers)
    assert first.status_code == 200, first.text
    first_data = first.json()
    assert first_data["total"] == 2
    assert first_data["existing"] == []
    created_ids = [item["id"] for item in first_data["created"]]
    assert created_ids == ["alpha-service", "beta-service"]
    assert db.get(Project, "alpha-service") is not None
    assert db.get(Project, "beta-service") is not None

    second = client.post("/api/projects/import-workspace", json=body, headers=headers)
    assert second.status_code == 200, second.text
    second_data = second.json()
    assert second_data["created"] == []
    assert second_data["existing"] == ["alpha-service", "beta-service"]
    assert second_data["total"] == 2


def test_import_workspace_rejects_invalid_workspace_json(db, client: TestClient) -> None:
    headers = _admin_headers(db, client)
    bad = client.post(
        "/api/projects/import-workspace",
        json={"workspace_json": {"settings": {"files.autoSave": "afterDelay"}}},
        headers=headers,
    )
    assert bad.status_code == 422, bad.text

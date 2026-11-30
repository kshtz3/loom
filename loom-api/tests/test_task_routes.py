"""Task routes: transition, evidence and event publishing through the registry.

**Validates: Requirements 8.1, 8.2, 22.4, 21.5**
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from lib.db import SessionLocal
from main import app
from models.identity import User
from models.project import Project
from models.work import Task
from rbac import accounts
from services import events

PASSWORD = "correct-horse-battery"
PROJECT = "taskrt-alpha"


@pytest.fixture
def published(monkeypatch) -> list[dict]:
    sent: list[dict] = []
    monkeypatch.setattr(events.bus, "publish", lambda envelope: sent.append(envelope) or True)
    return sent


@pytest.fixture
def api():
    session = SessionLocal()
    session.execute(delete(User))
    session.execute(delete(Project).where(Project.id == PROJECT))
    session.commit()
    accounts.create_user(session, email="tasks-admin@example.com", password=PASSWORD, role="admin")
    client = TestClient(app)
    reply = client.post("/api/auth/login", json={"email": "tasks-admin@example.com", "password": PASSWORD})
    headers = {"Authorization": "Bearer " + reply.json()["access_token"]}
    body = {"id": PROJECT, "name": "Task routes", "root_path": "/tmp/" + PROJECT}
    assert client.post("/api/projects", json=body, headers=headers).status_code == 201
    yield client, headers
    session.rollback()
    session.execute(delete(User))
    session.execute(delete(Project).where(Project.id == PROJECT))
    session.commit()
    session.close()


def _create(client, headers, **extra) -> dict:
    reply = client.post("/api/tasks", headers=headers, json={"project_id": PROJECT, "title": "Route task", **extra})
    assert reply.status_code == 200, reply.text
    return reply.json()


def _set_status(task_id: str, status: str) -> None:
    with SessionLocal() as session:
        session.get(Task, task_id).status = status
        session.commit()


def test_invalid_transition_returns_a_structured_error(api, published) -> None:
    client, headers = api
    task = _create(client, headers)
    reply = client.post(f"/api/tasks/{task['id']}/transition", headers=headers, json={"status": "done"})
    assert reply.status_code == 409
    assert reply.json()["error"]["code"] == "illegal_transition" and reply.json()["error"]["field"] == "status"
    direct = client.post(f"/api/tasks/{task['id']}/transition", headers=headers, json={"status": "running"})
    assert direct.status_code == 409 and direct.json()["error"]["field"] == "status"
    assert client.post(f"/api/tasks/{task['id']}/transition", headers=headers, json={"status": "nope"}).status_code == 422


def test_transition_publishes_the_event_envelope(api, published) -> None:
    client, headers = api
    task = _create(client, headers)
    published.clear()
    reply = client.post(f"/api/tasks/{task['id']}/transition", headers=headers, json={"status": "cancelled"})
    assert reply.status_code == 200 and reply.json()["status"] == "cancelled"
    moved = [e for e in published if e["type"] == "task.transitioned"]
    assert moved and moved[0]["project_id"] == PROJECT and moved[0]["event_id"] and moved[0]["occurred_at"]
    assert moved[0]["payload"]["event"]["data"]["to"] == "cancelled"
    listed = client.get(f"/api/projects/{PROJECT}/tasks", headers=headers).json()
    assert [t["id"] for t in listed] == [task["id"]]


def test_done_needs_evidence_and_evidence_is_listed(api, published) -> None:
    client, headers = api
    task = _create(client, headers, acceptance=["first"])
    _set_status(task["id"], "verifying")
    blocked = client.post(f"/api/tasks/{task['id']}/transition", headers=headers, json={"status": "done"})
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "missing_evidence"
    unknown = client.post(f"/api/tasks/{task['id']}/evidence", headers=headers,
                          json={"acceptance_criterion_id": "ac-9", "content": "x"})
    assert unknown.status_code == 422
    published.clear()
    added = client.post(f"/api/tasks/{task['id']}/evidence", headers=headers,
                        json={"acceptance_criterion_id": "ac-1", "evidence_type": "test", "content": "ok"})
    assert added.status_code == 201 and added.json()["checksum"].startswith("sha256:")
    assert any(e["type"] == "task.evidence_added" for e in published)
    rows = client.get(f"/api/tasks/{task['id']}/evidence", headers=headers).json()
    assert [r["acceptance_criterion_id"] for r in rows] == ["ac-1"]
    done = client.post(f"/api/tasks/{task['id']}/transition", headers=headers, json={"status": "done"})
    assert done.status_code == 200 and done.json()["status"] == "done"


def test_every_route_has_a_summary_and_response_model() -> None:
    for route in app.routes:
        if getattr(route, "path", "").startswith("/api/tasks") or "/tasks" in getattr(route, "path", ""):
            assert route.summary and route.response_model is not None, route.path

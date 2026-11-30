"""Typed agent messages: schema validation, project-scoped storage, time-ordered API and ack."""
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from lib.db import SessionLocal
from lib.timeutil import utcnow
from loom_common.errors import ValidationFailed
from main import app
from models.agent import Agent
from models.comms import AgentMessage
from models.identity import User
from models.project import Project
from models.work import Mission, Task
from rbac import accounts
from services import agent_messages, events

PASSWORD = "correct-horse-battery"
PROJECT_A = "amsg-alpha"
PROJECT_B = "amsg-beta"

VALID_PAYLOADS: dict[str, dict[str, Any]] = {
    "assignment": {"task_id": "task_1", "instructions": "Implement feature X", "role": "coder", "priority": 1},
    "progress": {"summary": "Halfway done", "percent_complete": 50, "step": "tests"},
    "finding": {"title": "Null deref", "details": "Missing guard in parser", "severity": "high", "evidence": ["line 42"]},
    "question": {"question": "Which port?", "context": "Docker setup", "options": ["8000", "8080"]},
    "blocker": {"reason": "Missing API key", "blocking_resource": "gateway", "needs_human": True},
    "dependency": {"depends_on_task_id": "task_0", "reason": "Needs schema migration", "blocking": True},
    "handoff": {"target_agent_id": "agent-b", "summary": "Ready for review", "artifacts": ["diff.patch"]},
    "review_request": {"artifact_ref": "pr/12", "summary": "Please review", "checklist": ["tests pass"]},
    "approval_request": {"action": "deploy", "reason": "Release v1", "risk_class": "high", "approval_id": "apr_1"},
    "completion": {"summary": "All tests pass", "artifacts": ["report.json"], "outcome": "success"},
    "failure": {"error": "Timeout calling upstream", "retryable": True, "details": "504 after 30s"},
}


@pytest.fixture
def published(monkeypatch) -> list[dict]:
    sent: list[dict] = []
    monkeypatch.setattr(events.bus, "publish", lambda envelope: sent.append(envelope) or True)
    return sent


@pytest.fixture
def api():
    session = SessionLocal()
    session.execute(delete(AgentMessage))
    session.execute(delete(Agent).where(Agent.id.in_(["agent-sender", "agent-recipient"])))
    session.execute(delete(User))
    session.execute(delete(Project).where(Project.id.in_([PROJECT_A, PROJECT_B])))
    session.commit()

    accounts.create_user(session, email="amsg-admin@example.com", password=PASSWORD, role="admin")
    session.add(Agent(id="agent-sender", display_name="Sender Agent"))
    session.add(Agent(id="agent-recipient", display_name="Recipient Agent"))
    session.commit()

    client = TestClient(app)
    reply = client.post("/api/auth/login", json={"email": "amsg-admin@example.com", "password": PASSWORD})
    headers = {"Authorization": "Bearer " + reply.json()["access_token"]}
    for pid in (PROJECT_A, PROJECT_B):
        resp = client.post("/api/projects", json={"id": pid, "name": pid, "root_path": f"/tmp/{pid}"}, headers=headers)
        assert resp.status_code == 201, resp.text

    yield client, headers

    session.rollback()
    session.execute(delete(AgentMessage))
    session.execute(delete(Agent).where(Agent.id.in_(["agent-sender", "agent-recipient"])))
    session.execute(delete(User))
    session.execute(delete(Project).where(Project.id.in_([PROJECT_A, PROJECT_B])))
    session.commit()
    session.close()


def test_all_11_message_types_have_schemas_and_validate() -> None:
    assert set(agent_messages.MESSAGE_TYPES) == set(VALID_PAYLOADS.keys())
    assert len(agent_messages.MESSAGE_TYPES) == 11
    schemas = agent_messages.message_json_schemas()
    assert set(schemas.keys()) == set(VALID_PAYLOADS.keys())
    for message_type, payload in VALID_PAYLOADS.items():
        validated = agent_messages.validate_agent_message(message_type, payload)
        assert isinstance(validated, dict)


@pytest.mark.parametrize(
    ("message_type", "payload", "expected_field"),
    [
        ("unknown_type", {"foo": "bar"}, "message_type"),
        ("assignment", {"instructions": "Missing task_id"}, "payload.task_id"),
        ("progress", {"summary": "Bad pct", "percent_complete": "fifty"}, "payload.percent_complete"),
        ("progress", {"summary": "Out of range", "percent_complete": 150}, "payload.percent_complete"),
        ("finding", {"title": "Bug", "details": "Oops", "severity": "bogus"}, "payload.severity"),
        ("failure", {"error": "Boom", "unexpected_extra": 1}, "payload.unexpected_extra"),
    ],
)
def test_validation_failed_names_failing_field(message_type: str, payload: dict[str, Any], expected_field: str) -> None:
    with pytest.raises(ValidationFailed) as exc_info:
        agent_messages.validate_agent_message(message_type, payload)
    exc = exc_info.value
    assert exc.code == "validation_failed"
    assert exc.retryable is False
    assert exc.field == expected_field
    assert expected_field.split(".")[-1] in exc.message


def test_api_accepts_all_11_types_and_rejects_invalid(api, published) -> None:
    client, headers = api
    for message_type, payload in VALID_PAYLOADS.items():
        reply = client.post(
            "/api/v1/agent-messages",
            headers=headers,
            json={
                "project_id": PROJECT_A,
                "sender_agent_id": "agent-sender",
                "recipient_agent_id": "agent-recipient",
                "message_type": message_type,
                "payload": payload,
            },
        )
        assert reply.status_code == 201, reply.text
        body = reply.json()
        assert body["error"] is None
        assert body["data"]["message_type"] == message_type
        assert body["data"]["project_id"] == PROJECT_A
        assert body["data"]["status"] == "queued"

    bad_type = client.post(
        "/api/v1/agent-messages",
        headers=headers,
        json={
            "project_id": PROJECT_A,
            "sender_agent_id": "agent-sender",
            "message_type": "not_a_type",
            "payload": {},
        },
    )
    assert bad_type.status_code == 422
    err = bad_type.json()["error"]
    assert err["code"] == "validation_failed"
    assert err["field"] == "message_type"
    assert err["retryable"] is False

    bad_payload = client.post(
        "/api/v1/agent-messages",
        headers=headers,
        json={
            "project_id": PROJECT_A,
            "sender_agent_id": "agent-sender",
            "message_type": "review_request",
            "payload": {"summary": "Missing artifact_ref"},
        },
    )
    assert bad_payload.status_code == 422
    err2 = bad_payload.json()["error"]
    assert err2["code"] == "validation_failed"
    assert err2["field"] == "payload.artifact_ref"
    assert "artifact_ref" in err2["message"]
    assert err2["retryable"] is False


def test_time_ordered_listing_scoped_by_project_and_filters(api, published) -> None:
    client, headers = api
    with SessionLocal() as db:
        t_a = Task(id="task-a", project_id=PROJECT_A, title="Task A")
        t_b = Task(id="task-b", project_id=PROJECT_B, title="Task B")
        m_a = Mission(id="mission-a", project_id=PROJECT_A, goal="Mission A")
        db.add_all([t_a, t_b, m_a])
        db.commit()

        base_time = utcnow()
        msg_late = AgentMessage(
            id="amsg_late",
            project_id=PROJECT_A,
            task_id="task-a",
            mission_id="mission-a",
            sender_agent_id="agent-sender",
            recipient_agent_id="agent-recipient",
            message_type="progress",
            payload={"summary": "Second", "percent_complete": 80},
            created_at=base_time + timedelta(seconds=10),
        )
        msg_early = AgentMessage(
            id="amsg_early",
            project_id=PROJECT_A,
            task_id="task-a",
            mission_id="mission-a",
            sender_agent_id="agent-sender",
            recipient_agent_id="agent-recipient",
            message_type="assignment",
            payload={"task_id": "task-a", "instructions": "First"},
            created_at=base_time,
        )
        msg_other_project = AgentMessage(
            id="amsg_other",
            project_id=PROJECT_B,
            task_id="task-b",
            sender_agent_id="agent-sender",
            recipient_agent_id="agent-recipient",
            message_type="finding",
            payload={"title": "Other", "details": "In project B"},
            created_at=base_time + timedelta(seconds=5),
        )
        db.add_all([msg_late, msg_early, msg_other_project])
        db.commit()

    listed_a = client.get(
        "/api/v1/agent-messages",
        params={"project_id": PROJECT_A},
        headers=headers,
    )
    assert listed_a.status_code == 200
    ids_a = [item["id"] for item in listed_a.json()["data"]]
    assert ids_a == ["amsg_early", "amsg_late"]

    filtered = client.get(
        "/api/v1/agent-messages",
        params={
            "project_id": PROJECT_A,
            "task_id": "task-a",
            "mission_id": "mission-a",
            "recipient_agent_id": "agent-recipient",
        },
        headers=headers,
    )
    assert filtered.status_code == 200
    assert [item["id"] for item in filtered.json()["data"]] == ["amsg_early", "amsg_late"]

    listed_b = client.get(
        "/api/v1/agent-messages",
        params={"project_id": PROJECT_B},
        headers=headers,
    )
    assert listed_b.status_code == 200
    assert [item["id"] for item in listed_b.json()["data"]] == ["amsg_other"]


def test_ack_agent_message_and_missing(api, published) -> None:
    client, headers = api
    created = client.post(
        "/api/v1/agent-messages",
        headers=headers,
        json={
            "project_id": PROJECT_A,
            "sender_agent_id": "agent-sender",
            "message_type": "completion",
            "payload": {"summary": "Done"},
        },
    )
    assert created.status_code == 201
    msg_id = created.json()["data"]["id"]

    ack_reply = client.post(f"/api/v1/agent-messages/{msg_id}/ack", headers=headers)
    assert ack_reply.status_code == 200
    assert ack_reply.json()["data"]["status"] == "acknowledged"
    assert ack_reply.json()["data"]["acked_at"] is not None

    missing_ack = client.post("/api/v1/agent-messages/amsg_missing/ack", headers=headers)
    assert missing_ack.status_code == 404
    assert missing_ack.json()["error"]["code"] == "not_found"

"""Tests for Attempt context lookup and reporting endpoints consumed by loom-mcp."""
import uuid

from fastapi.testclient import TestClient

from config import settings
from lib.db import session_scope
from main import app
from models.agent import Agent
from models.comms import Event
from models.coordination import Attempt
from models.project import Project
from models.work import Task
from sqlalchemy import delete, select


def test_attempt_context_and_report_lifecycle() -> None:
    suffix = uuid.uuid4().hex[:8]
    pid = f"p-att-{suffix}"
    tid = f"t-att-{suffix}"
    aid = f"ag-att-{suffix}"
    att_id = f"a-att-{suffix}"
    headers = {"X-Loom-Token": settings.api_token}

    with session_scope() as db:
        db.add(Project(id=pid, name=f"Attempt {suffix}", root_path="/projects/demo"))
        db.add(Agent(id=aid, display_name="Test Worker", runtime="loom_agent"))
        db.flush()
        db.add(Task(id=tid, project_id=pid, title="Verify attempt contract", status="running", assigned_agent_id=aid))
        db.flush()
        db.add(Attempt(id=att_id, task_id=tid, agent_id=aid))
        db.commit()

    client = TestClient(app)
    try:
        ctx_res = client.get(f"/api/attempts/{att_id}", headers=headers)
        assert ctx_res.status_code == 200
        body = ctx_res.json()
        assert body["attempt_id"] == att_id
        assert body["task_id"] == tid
        assert body["project_id"] == pid
        assert body["agent_id"] == aid
        assert body["task"]["title"] == "Verify attempt contract"

        prog = client.post(
            f"/api/attempts/{att_id}/report",
            headers=headers,
            json={"kind": "progress", "note": "step 1", "step": 1},
        )
        assert prog.status_code == 200 and prog.json() == {"ok": True, "stop": False}

        ev = client.post(
            f"/api/attempts/{att_id}/report",
            headers=headers,
            json={"kind": "evidence", "evidence_kind": "shell", "summary": "pytest", "data": {"ok": True}},
        )
        assert ev.status_code == 200 and ev.json()["ok"] is True

        fail = client.post(
            f"/api/attempts/{att_id}/report",
            headers=headers,
            json={"kind": "fail", "reason": "expected test assertion failure"},
        )
        assert fail.status_code == 200 and fail.json()["ok"] is True

        with session_scope() as db:
            kinds = set(db.scalars(select(Event.kind).where(Event.project_id == pid)))
            assert {"task.progress", "task.evidence", "agent.failure_reported"} <= kinds
    finally:
        with session_scope() as db:
            db.execute(delete(Event).where(Event.project_id == pid))
            db.execute(delete(Attempt).where(Attempt.id == att_id))
            db.execute(delete(Task).where(Task.id == tid))
            db.execute(delete(Agent).where(Agent.id == aid))
            db.execute(delete(Project).where(Project.id == pid))
            db.commit()

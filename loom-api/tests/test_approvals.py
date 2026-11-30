"""Risk classification, approval lifecycle, expiry, separation of duties and approved project deletion.

**Validates: Requirements 30.1, 30.2, 30.3, 30.4, 30.5, 3.6**
"""
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from approvals import project_delete, risk
from approvals import service as approvals
from lib.db import SessionLocal, session_scope
from lib.exceptions import AuthorizationError, ConflictError, NotFoundError, ValidationFailed
from lib.timeutil import utcnow
from main import app
from models.audit_log import AuditLog
from models.comms import Event
from models.coordination import Approval, RiskClass
from models.identity import User
from models.project import Project
from models.run import Run
from models.work import Task
from rbac import accounts
from registry.risk import DEFAULT_RISK_CLASSES
from scheduler import jobs

PASSWORD = "correct-horse-battery"
PID = "apr-alpha"


@pytest.fixture
def db():
    session = SessionLocal()
    _wipe(session)
    yield session
    session.rollback()
    _wipe(session)
    session.close()


def _wipe(session) -> None:
    session.execute(delete(Approval))
    session.execute(delete(User))
    session.execute(delete(Project).where(Project.id.like("apr-%")))
    session.execute(delete(RiskClass).where(RiskClass.operation.like("custom_%")))
    for operation, (level, _) in DEFAULT_RISK_CLASSES.items():
        row = session.get(RiskClass, operation)
        if row is not None:
            row.risk_class = level
    session.commit()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _login(client: TestClient, email: str) -> dict[str, str]:
    reply = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert reply.status_code == 200, reply.text
    return {"Authorization": "Bearer " + reply.json()["access_token"]}


@pytest.fixture
def world(db, client):
    accounts.create_user(db, email="boss@example.com", password=PASSWORD, role="admin")
    accounts.create_user(db, email="second@example.com", password=PASSWORD, role="admin")
    member = accounts.create_user(db, email="dev@example.com", password=PASSWORD, role="maintainer")
    boss = _login(client, "boss@example.com")
    body = {"id": PID, "name": "Alpha", "root_path": "/tmp/alpha"}
    assert client.post("/api/projects", json=body, headers=boss).status_code == 201
    accounts.set_membership(db, member.id, PID, "maintainer")
    return {"boss": boss, "second": _login(client, "second@example.com"), "dev": _login(client, "dev@example.com")}


def _audit_actions(project_id: str) -> list[str]:
    with session_scope() as s:
        return list(s.scalars(select(AuditLog.action).where(AuditLog.project_id == project_id)))


def _event_kinds(project_id: str) -> list[str]:
    with session_scope() as s:
        return list(s.scalars(select(Event.kind).where(Event.project_id == project_id)))


def _pending(client, headers) -> dict:
    reply = client.delete(f"/api/projects/{PID}", headers=headers)
    assert reply.status_code == 202, reply.text
    return reply.json()["approval"]


def test_default_risk_table_matches_the_documented_classes(db) -> None:
    for operation, (level, _) in DEFAULT_RISK_CLASSES.items():
        assert risk.classify(db, operation) == level
    assert risk.classify(db, "never_heard_of_it") == "high"
    assert risk.is_high(db, "deployment") and not risk.is_high(db, "read_files")


def test_risk_table_is_editable_and_validated(db, world, client) -> None:
    reply = client.put("/api/risk-classes/custom_op", json={"risk_class": "medium", "description": "x"},
                       headers=world["boss"])
    assert reply.status_code == 200 and risk.classify(db, "custom_op") == "medium"
    again = client.put("/api/risk-classes/custom_op", json={"risk_class": "low"}, headers=world["boss"])
    assert again.json()["description"] == "x" and again.json()["risk_class"] == "low"
    assert client.put("/api/risk-classes/custom_op", json={"risk_class": "extreme"}, headers=world["boss"]).status_code == 422
    assert client.put("/api/risk-classes/custom_op", json={"risk_class": "low"}, headers=world["dev"]).status_code == 403
    assert any(r["operation"] == "custom_op" for r in client.get("/api/risk-classes", headers=world["dev"]).json())
    with pytest.raises(ValidationFailed):
        risk.set_class(db, "custom_op", "bad", None, "tester")
    assert "risk_class.change" in [a.action for a in _audits("custom_op:low")]


def _audits(target: str) -> list[AuditLog]:
    with session_scope() as s:
        return list(s.scalars(select(AuditLog).where(AuditLog.target == target)))


def test_delete_creates_one_pending_approval_and_notifies(db, world, client) -> None:
    first = _pending(client, world["boss"])
    second = _pending(client, world["boss"])
    assert first["id"] == second["id"] and first["status"] == "pending"
    assert first["risk_class"] == "high" and first["operation"] == "delete_persistent_data"
    assert first["target"] == f"project:{PID}"
    hours = (approvals.get(db, first["id"]).expires_at - approvals.get(db, first["id"]).requested_at)
    assert hours == timedelta(hours=24)
    assert "approval.requested" in _event_kinds(PID) and "approval.requested" in _audit_actions(PID)
    assert db.get(Project, PID) is not None


def test_grant_deletes_the_project_and_keeps_the_audit_trail(db, world, client, tmp_path) -> None:
    approval = _pending(client, world["boss"])
    reply = client.post(f"/api/approvals/{approval['id']}/decide",
                        json={"decision": "grant", "reason": "agreed"}, headers=world["second"])
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body["status"] == "granted" and body["reason"] == "agreed" and body["decided_by"]
    assert body["result"]["deleted"] == PID
    db.expire_all()
    assert db.get(Project, PID) is None
    assert "project.deleted" in _audit_actions(PID) and "approval.granted" in _audit_actions(PID)
    assert "project.deleted" in _event_kinds(PID)
    assert client.delete(f"/api/projects/{PID}", headers=world["boss"]).status_code == 404


def test_deny_keeps_the_project_and_cannot_be_decided_twice(db, world, client) -> None:
    approval = _pending(client, world["boss"])
    url = f"/api/approvals/{approval['id']}/decide"
    assert client.post(url, json={"decision": "deny", "reason": "no"}, headers=world["boss"]).json()["status"] == "denied"
    assert db.get(Project, PID) is not None
    assert client.post(url, json={"decision": "grant"}, headers=world["boss"]).status_code == 409
    assert client.post(url, json={"decision": "maybe"}, headers=world["boss"]).status_code == 422
    assert client.post(url, json={"decision": "grant"}, headers=world["dev"]).status_code == 403
    assert client.post("/api/approvals/missing/decide", json={"decision": "grant"}, headers=world["boss"]).status_code == 404


def test_separation_of_duties_rejects_the_requester(db, world, client) -> None:
    body = {"separation_of_duties": True}
    assert client.patch(f"/api/projects/{PID}", json=body, headers=world["boss"]).json()["separation_of_duties"] is True
    approval = _pending(client, world["boss"])
    url = f"/api/approvals/{approval['id']}/decide"
    assert client.post(url, json={"decision": "grant"}, headers=world["boss"]).status_code == 403
    assert db.get(Project, PID) is not None
    assert client.post(url, json={"decision": "grant"}, headers=world["second"]).status_code == 200


def test_same_identity_may_decide_when_the_project_does_not_require_separation(db, world, client) -> None:
    approval = _pending(client, world["boss"])
    reply = client.post(f"/api/approvals/{approval['id']}/decide", json={"decision": "deny"}, headers=world["boss"])
    assert reply.status_code == 200


def test_expiry_aborts_the_operation(db, world, client) -> None:
    approval = _pending(client, world["boss"])
    row = approvals.get(db, approval["id"])
    row.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert jobs.run_approval_expiry() == "expired=1"
    db.expire_all()
    assert approvals.get(db, approval["id"]).decision == "expired"
    assert db.get(Project, PID) is not None
    assert "approval.expired" in _event_kinds(PID) and "approval.expired" in _audit_actions(PID)
    assert client.post(f"/api/approvals/{approval['id']}/decide", json={"decision": "grant"},
                       headers=world["second"]).status_code == 409
    assert jobs.run_approval_expiry() == "expired=0"
    fresh = _pending(client, world["boss"])
    assert fresh["id"] != approval["id"]


def test_deciding_after_the_deadline_expires_instead(db, world, client) -> None:
    approval = _pending(client, world["boss"])
    row = approvals.get(db, approval["id"])
    row.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    reply = client.post(f"/api/approvals/{approval['id']}/decide", json={"decision": "grant"}, headers=world["second"])
    assert reply.status_code == 409 and db.get(Project, PID) is not None
    db.expire_all()
    assert approvals.get(db, approval["id"]).decision == "expired"


def test_expired_pending_is_replaced_by_a_new_request(db, world) -> None:
    first = approvals.request(db, project_id=PID, operation="deployment", requested_by="u1", target="env:prod")
    first.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    second = approvals.request(db, project_id=PID, operation="deployment", requested_by="u1", target="env:prod")
    assert second.id != first.id and first.decision == "expired"


def test_task_is_blocked_while_waiting_and_resumes_on_grant(db, world) -> None:
    task = Task(id="apr-t1", project_id=PID, title="Publish", status="running")
    db.add(task)
    db.commit()
    row = approvals.request(db, project_id=PID, operation="external_publish", requested_by="agent-1",
                            task_id=task.id)
    db.refresh(task)
    assert task.status == "blocked" and row.risk_class == "high"
    assert [a["id"] for a in approvals.list_approvals(db, PID, "pending")] == [row.id]
    view = approvals.decide(db, row.id, "grant", "boss", "ok")
    db.refresh(task)
    assert task.status == "ready" and view["result"] == {"executed": False}
    assert approvals.list_approvals(db, PID, "pending") == [] and len(approvals.list_approvals(db, PID, "granted")) == 1


def test_denied_task_stays_blocked_and_foreign_task_is_rejected(db, world) -> None:
    task = Task(id="apr-t2", project_id=PID, title="Publish", status="running")
    db.add(task)
    db.commit()
    row = approvals.request(db, project_id=PID, operation="deployment", requested_by="agent-1", task_id=task.id)
    approvals.decide(db, row.id, "deny", "boss")
    db.refresh(task)
    assert task.status == "blocked"
    with pytest.raises(ValidationFailed):
        approvals.request(db, project_id=PID, operation="deployment", requested_by="a", task_id="nope")
    with pytest.raises(ValidationFailed):
        approvals.request(db, project_id="apr-missing", operation="deployment", requested_by="a")
    with pytest.raises(NotFoundError):
        approvals.get(db, "missing")


def test_membership_scopes_the_approval_list(db, world, client) -> None:
    approval = _pending(client, world["boss"])
    listed = client.get("/api/approvals", headers=world["dev"]).json()
    assert [a["id"] for a in listed] == [approval["id"]]
    assert client.get(f"/api/approvals/{approval['id']}", headers=world["dev"]).status_code == 200
    accounts_ = client.get("/api/approvals?status=pending&project_id=" + PID, headers=world["boss"]).json()
    assert len(accounts_) == 1


def test_low_risk_reclassification_deletes_without_approval(db, world, client) -> None:
    risk.set_class(db, "delete_persistent_data", "medium", None, "tester")
    reply = client.delete(f"/api/projects/{PID}", headers=world["boss"])
    assert reply.status_code == 200 and reply.json()["status"] == "deleted"
    db.expire_all()
    assert db.get(Project, PID) is None


def test_decision_errors_are_typed(db, world) -> None:
    row = approvals.request(db, project_id=PID, operation="deployment", requested_by="boss")
    db.get(Project, PID).separation_of_duties = True
    db.commit()
    with pytest.raises(AuthorizationError):
        approvals.decide(db, row.id, "grant", "boss")
    approvals.decide(db, row.id, "deny", "other")
    with pytest.raises(ConflictError):
        approvals.decide(db, row.id, "deny", "other")


def test_delete_cancels_live_runs(db, world) -> None:
    task = Task(id="apr-t3", project_id=PID, title="Busy", status="running")
    db.add(task)
    db.flush()
    db.add(Run(id="apr-r1", task_id=task.id, project_id=PID, status="running", prompt="p", cwd="/x"))
    db.commit()
    result = project_delete.remove_project(db, PID, "boss")
    assert result["runs_cancelled"] == 1 and result["deleted"] == PID
    assert "run.cancelled" in _event_kinds(PID)


def test_worktree_removal_is_confined_to_the_workspaces_base(tmp_path: Path) -> None:
    base = tmp_path / "workspaces"
    inside = base / "proj"
    (inside / "wt").mkdir(parents=True)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    assert project_delete.remove_worktrees(str(inside), base) == "removed" and not inside.exists()
    assert project_delete.remove_worktrees(str(inside), base) == "absent"
    assert project_delete.remove_worktrees(str(outside), base) == "skipped_outside_workspaces"
    assert project_delete.remove_worktrees(str(base), base) == "skipped_outside_workspaces"
    assert project_delete.remove_worktrees("", base) == "none"
    assert outside.exists()


def test_worktree_removal_failure_is_reported(tmp_path: Path, monkeypatch) -> None:
    base = tmp_path / "w"
    (base / "p").mkdir(parents=True)

    def boom(_path) -> None:
        raise OSError("busy")

    monkeypatch.setattr(project_delete.shutil, "rmtree", boom)
    assert project_delete.remove_worktrees(str(base / "p"), base) == "failed"


def test_missing_project_cannot_be_removed(db) -> None:
    with pytest.raises(NotFoundError):
        project_delete.remove_project(db, "apr-nope", "boss")

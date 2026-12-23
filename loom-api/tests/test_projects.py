"""Project CRUD, membership scoping, cross-project references and the event stream scope."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from config import settings
from lib.db import SessionLocal, session_scope
from lib.exceptions import ValidationFailed
from lib.schemas import MessageIn
from main import app
from models.agent import Agent
from models.audit_log import AuditLog
from models.comms import Event, Message
from models.credential import Credential, CredentialPool, CredentialPoolMember
from models.identity import User
from models.project import Project, ProjectAgent
from models.work import Mission
from rbac import accounts, policy, sessions
from rbac.middleware import authorize, session_principal
from rbac.sessions import Principal
from routers.stream import _visible_projects
from services import messages

PASSWORD = "correct-horse-battery"
PROJECT_A = "iso-alpha"
PROJECT_B = "iso-bravo"


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(delete(Message))
    session.execute(delete(User))
    session.execute(delete(Project).where(Project.id.like("iso-%")))
    session.commit()
    yield session
    session.rollback()
    session.execute(delete(Message))
    session.execute(delete(User))
    session.execute(delete(Project).where(Project.id.like("iso-%")))
    session.commit()
    session.close()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _headers(client: TestClient, email: str) -> dict[str, str]:
    reply = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert reply.status_code == 200, reply.text
    return {"Authorization": "Bearer " + reply.json()["access_token"]}


def _user(db, email: str, role: str):
    return accounts.create_user(db, email=email, password=PASSWORD, role=role)


def _project(client: TestClient, admin: dict[str, str], project_id: str) -> dict:
    body = {"id": project_id, "name": project_id.title(), "root_path": "/tmp/" + project_id}
    reply = client.post("/api/projects", json=body, headers=admin)
    assert reply.status_code == 201, reply.text
    return reply.json()


@pytest.fixture
def world(db, client):
    """An admin, a maintainer who belongs to project A only, and two projects."""
    _user(db, "admin@example.com", "admin")
    member = _user(db, "member@example.com", "maintainer")
    admin = _headers(client, "admin@example.com")
    _project(client, admin, PROJECT_A)
    _project(client, admin, PROJECT_B)
    accounts.set_membership(db, member.id, PROJECT_A, "maintainer")
    return {"admin": admin, "member": _headers(client, "member@example.com"), "user": member}


def _denials(project_id: str) -> list[AuditLog]:
    with session_scope() as db:
        query = select(AuditLog).where(AuditLog.action == "authz.denied", AuditLog.project_id == project_id)
        return list(db.scalars(query))


def test_projects_get_their_own_isolated_resources(world, client) -> None:
    first = client.get(f"/api/projects/{PROJECT_A}", headers=world["admin"]).json()
    second = client.get(f"/api/projects/{PROJECT_B}", headers=world["admin"]).json()
    for field in ("worktree_root", "network_name", "knowledge_partition"):
        assert first[field] and first[field] != second[field]
    assert first["network_name"] == f"loom-net-{PROJECT_A}"
    assert first["board"]["columns"] and first["env_vars"] == {} and first["budget_cents"] is None


def test_project_settings_are_stored_and_validated(world, client) -> None:
    patch = {"env_vars": {"MODE": "test"}, "budget_cents": 500, "board": {"columns": ["todo"]}}
    reply = client.patch(f"/api/projects/{PROJECT_A}", json=patch, headers=world["admin"])
    assert reply.status_code == 200
    assert reply.json()["env_vars"] == {"MODE": "test"} and reply.json()["budget_cents"] == 500
    bad = client.patch(f"/api/projects/{PROJECT_A}", json={"env_vars": {"bad name": "x"}}, headers=world["admin"])
    assert bad.status_code == 422


def test_list_shows_only_member_projects(world, client) -> None:
    mine = client.get("/api/projects", headers=world["member"]).json()
    assert [row["id"] for row in mine] == [PROJECT_A]
    every = {row["id"] for row in client.get("/api/projects", headers=world["admin"]).json()}
    assert {PROJECT_A, PROJECT_B} <= every


def test_non_member_is_denied_and_audited(world, client) -> None:
    reply = client.get(f"/api/projects/{PROJECT_B}", headers=world["member"])
    assert reply.status_code == 403
    denied = _denials(PROJECT_B)
    assert denied and denied[-1].actor_user_id == world["user"].id


def test_project_id_given_only_in_a_body_is_membership_checked(world, client) -> None:
    body = {"project_id": PROJECT_B, "title": "Cross project write"}
    assert client.post("/api/tasks", json=body, headers=world["member"]).status_code == 403
    assert _denials(PROJECT_B)
    own = client.post("/api/tasks", json={**body, "project_id": PROJECT_A}, headers=world["member"])
    assert own.status_code == 200


def test_records_addressed_by_id_follow_their_project(world, client) -> None:
    task = client.post("/api/tasks", json={"project_id": PROJECT_B, "title": "Bravo work"},
                       headers=world["admin"]).json()
    assert client.post(f"/api/tasks/{task['id']}/cancel", headers=world["member"]).status_code == 403
    assert client.post(f"/api/tasks/{task['id']}/cancel", headers=world["admin"]).status_code == 200


def test_task_inserts_reject_cross_project_references(world, client, db) -> None:
    db.add(Mission(id="iso-m1", project_id=PROJECT_B, goal="A mission of project bravo"))
    db.commit()
    other = client.post("/api/tasks", json={"project_id": PROJECT_B, "title": "Bravo task"},
                        headers=world["admin"]).json()
    base = {"project_id": PROJECT_A, "title": "Alpha task"}
    for extra in ({"mission_id": "iso-m1"}, {"parent_id": other["id"]}, {"depends_on": [other["id"]]}):
        reply = client.post("/api/tasks", json={**base, **extra}, headers=world["admin"])
        assert reply.status_code == 422, extra


def test_message_rejects_a_task_of_another_project(world, client) -> None:
    other = client.post("/api/tasks", json={"project_id": PROJECT_B, "title": "Bravo task"},
                        headers=world["admin"]).json()
    body = {"recipient": "all", "body": "hello", "project_id": PROJECT_A, "task_id": other["id"]}
    with session_scope() as db, pytest.raises(ValidationFailed, match="not a task of"):
        messages.send(db, MessageIn(**body))

def test_archive_hides_the_project_and_blocks_new_work(world, client) -> None:
    reply = client.post(f"/api/projects/{PROJECT_B}/archive", headers=world["admin"])
    assert reply.status_code == 200 and reply.json()["archived_at"]
    assert client.post(f"/api/projects/{PROJECT_B}/archive", headers=world["admin"]).status_code == 200
    ids = {row["id"] for row in client.get("/api/projects", headers=world["admin"]).json()}
    assert PROJECT_B not in ids
    shown = client.get("/api/projects?include_archived=true", headers=world["admin"]).json()
    assert PROJECT_B in {row["id"] for row in shown}
    task = client.post("/api/tasks", json={"project_id": PROJECT_B, "title": "Late work"}, headers=world["admin"])
    assert task.status_code == 409
    assert client.patch(f"/api/projects/{PROJECT_B}", json={"status": "active"}, headers=world["admin"]).status_code == 409


def test_archive_and_delete_need_admin_and_delete_waits_for_approval(world, client) -> None:
    assert client.post(f"/api/projects/{PROJECT_A}/archive", headers=world["member"]).status_code == 403
    assert client.delete(f"/api/projects/{PROJECT_A}", headers=world["member"]).status_code == 403
    pending = client.delete(f"/api/projects/{PROJECT_A}", headers=world["admin"])
    assert pending.status_code == 202 and pending.json()["status"] == "pending_approval"
    assert client.get(f"/api/projects/{PROJECT_A}", headers=world["admin"]).status_code == 200

def test_credential_audit_records_the_signed_in_actor(world, client, db, monkeypatch) -> None:
    monkeypatch.setattr(settings, "encryption_key", "test-key-A-0123456789abcdef")
    body = {"provider": "openai", "secret": "sk-" + "x" * 30}
    reply = client.post("/api/credentials", json=body, headers=world["admin"])
    assert reply.status_code == 201, reply.text
    admin_id = accounts.find_by_email(db, "admin@example.com").id
    with session_scope() as db:
        row = db.scalars(select(AuditLog).where(AuditLog.action == "credential.create")
                         .order_by(AuditLog.id.desc())).first()
        assert row is not None and row.actor_user_id == admin_id


def test_stream_scope_follows_membership(world) -> None:
    member = Principal(user_id=world["user"].id, role="maintainer")
    assert _visible_projects(member, None) == {PROJECT_A}
    assert _visible_projects(member, [PROJECT_A, PROJECT_B]) == {PROJECT_A}
    assert _visible_projects(member, [PROJECT_B]) == set()
    assert _visible_projects(Principal(user_id="x", role="admin"), None) is None
    assert _visible_projects(Principal(user_id="x", role="owner"), [PROJECT_B]) == {PROJECT_B}
    assert _visible_projects(Principal(user_id="svc", role="admin", service=True), None) is None


def _stream_token(headers: dict[str, str]) -> str:
    """A stream-only token for the session behind `headers`. The console streams with its bearer header."""
    principal = session_principal(headers["Authorization"].split(" ")[1])
    assert principal is not None
    return sessions.issue_stream_token(principal)


def test_stream_cookie_authenticates_the_stream_path_only(world, client) -> None:
    assert client.get(policy.STREAM_PATH).status_code == 401
    assert client.post(policy.STREAM_AUTH_PATH, headers=world["member"]).status_code in (404, 405)
    cookie = _stream_token(world["member"])
    assert authorize(None, None, "GET", policy.STREAM_PATH, None, None, cookie).status == 200
    assert authorize(None, None, "GET", "/api/projects", None, None, cookie).status == 401
    assert authorize(cookie, None, "GET", "/api/projects", None, None, None).status == 401


def test_stream_cookie_dies_with_the_session(world, client) -> None:
    cookie = _stream_token(world["member"])
    assert authorize(None, None, "GET", policy.STREAM_PATH, None, None, cookie).status == 200
    assert client.post("/api/auth/logout", headers=world["member"]).status_code in (200, 204)
    assert authorize(None, None, "GET", policy.STREAM_PATH, None, None, cookie).status == 401


def test_forged_stream_token_is_rejected(db) -> None:
    user = _user(db, "someone@example.com", "viewer")
    token, _ = sessions.issue(db, user)
    assert sessions.resolve_stream(db, token) is None
    assert sessions.resolve_stream(db, "not-a-token") is None


def _make_world_records(client, world) -> None:
    for project in (PROJECT_A, PROJECT_B):
        body = {"project_id": project, "title": f"{project} task"}
        assert client.post("/api/tasks", json=body, headers=world["admin"]).status_code == 200
        mission = {"project_id": project, "goal": f"{project} mission goal"}
        assert client.post("/api/missions", json=mission, headers=world["admin"]).status_code == 200
        note = {"recipient": "all", "body": "hello", "project_id": project}
        assert client.post("/api/messages", json=note, headers=world["admin"]).status_code == 200


@pytest.mark.parametrize("path", ["/api/tasks", "/api/missions", "/api/runs", "/api/messages", "/api/events"])
def test_lists_without_project_id_are_scoped_to_memberships(world, client, path) -> None:
    _make_world_records(client, world)
    member_rows = client.get(path, headers=world["member"]).json()
    admin_rows = client.get(path, headers=world["admin"]).json()
    assert {row.get("project_id") for row in member_rows} <= {PROJECT_A, None}
    if path != "/api/runs":
        assert PROJECT_A in {row.get("project_id") for row in member_rows}
        assert PROJECT_B in {row.get("project_id") for row in admin_rows}


def test_event_export_is_scoped_to_memberships(world, client) -> None:
    _make_world_records(client, world)
    rows = client.get("/api/events/export", headers=world["member"]).json()
    assert PROJECT_B not in {row.get("project_id") for row in rows}


def _replayed_projects(client: TestClient, token: str, after: int) -> set[str | None]:
    with client.websocket_connect("/ws/events") as ws:
        ws.send_json({"token": token, "after": after})
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        return {ws.receive_json()["event"].get("project_id") for _ in range(hello["replayed"])}


def test_websocket_replay_is_scoped_to_memberships(world, client) -> None:
    with session_scope() as db:
        before = db.scalar(select(func.coalesce(func.max(Event.id), 0)))
    _make_world_records(client, world)
    member_token = world["member"]["Authorization"].split(" ")[1]
    admin_token = world["admin"]["Authorization"].split(" ")[1]
    assert PROJECT_B not in _replayed_projects(client, member_token, before)
    assert PROJECT_A in _replayed_projects(client, member_token, before)
    assert {PROJECT_A, PROJECT_B} <= _replayed_projects(client, admin_token, before)


def test_websocket_rejects_a_bad_token(client) -> None:
    with client.websocket_connect("/ws/events") as ws:
        ws.send_json({"token": "forged"})
        assert ws.receive_json()["detail"] == "unauthorized"


def test_project_readiness_checklist(world, client, db, tmp_path) -> None:
    """GET /api/projects/{id}/readiness inspects workspace, git, pool, sandbox workers, and autonomy."""
    ws_dir = tmp_path / "ready-proj"
    (ws_dir / ".git").mkdir(parents=True)
    proj = db.get(Project, PROJECT_A)
    proj.root_path = str(ws_dir)
    proj.autonomous = True
    db.add(Credential(id="cred-ready-1", provider="nvidia", encrypted_secret="enc", masked_display="nv***"))
    db.add(CredentialPool(id="pool-ready-1", project_id=PROJECT_A, name="primary"))
    db.flush()
    db.add(CredentialPoolMember(pool_id="pool-ready-1", credential_id="cred-ready-1"))
    db.add(Agent(id="sbx-ready-1", display_name="Sandbox Ready", runtime="loom_agent",
                 project_id=PROJECT_A, accepting_work=True, max_concurrency=1))
    db.flush()
    db.add(ProjectAgent(project_id=PROJECT_A, agent_id="sbx-ready-1"))
    db.commit()
    try:
        res = client.get(f"/api/projects/{PROJECT_A}/readiness", headers=world["member"])
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["ready"] is True and data["git_ready"] is True
        assert data["pool_ready"] is True and data["sandbox_ready"] is True and data["missing"] == []
        assert client.get(f"/api/projects/{PROJECT_B}/readiness", headers=world["member"]).status_code == 403
    finally:
        db.execute(delete(ProjectAgent).where(ProjectAgent.agent_id == "sbx-ready-1"))
        db.execute(delete(Agent).where(Agent.id == "sbx-ready-1"))
        db.execute(delete(CredentialPoolMember).where(CredentialPoolMember.pool_id == "pool-ready-1"))
        db.execute(delete(CredentialPool).where(CredentialPool.id == "pool-ready-1"))
        db.execute(delete(Credential).where(Credential.id == "cred-ready-1"))
        db.commit()

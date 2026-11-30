"""Authentication, sessions and central RBAC enforcement."""
from datetime import timedelta

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from hypothesis import given, strategies as st
from sqlalchemy import delete, select

from config import settings
from lib.db import SessionLocal, session_scope
from lib.timeutil import utcnow
from main import app
from models.audit_log import AuditLog
from models.identity import ProjectMembership, User, UserSession
from models.project import Project
from rbac import accounts, policy, sessions

PASSWORD = "correct-horse-battery"
NON_API_PUBLIC_PATHS = {"/health"}


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(delete(User))
    session.execute(delete(Project).where(Project.id.like("auth-%")))
    session.commit()
    yield session
    session.close()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _make_user(db, email: str, role: str):
    return accounts.create_user(db, email=email, password=PASSWORD, role=role)


def _login(client: TestClient, email: str | None, password: str = PASSWORD):
    body = {"password": password} if email is None else {"email": email, "password": password}
    return client.post("/api/auth/login", json=body)


def _bearer(client: TestClient, email: str) -> dict[str, str]:
    reply = _login(client, email)
    assert reply.status_code == 200, reply.text
    return {"Authorization": "Bearer " + reply.json()["access_token"]}


def _denials(target: str) -> list[AuditLog]:
    with session_scope() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "authz.denied", AuditLog.target == target))
        return list(rows)


def test_every_registered_route_rejects_an_unauthenticated_call(client: TestClient) -> None:
    checked = 0
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        if not route.path.startswith("/api/"):
            assert route.path in NON_API_PUBLIC_PATHS, f"{route.path} is outside the guarded /api/ prefix"
            continue
        if route.path in policy.PUBLIC_PATHS:
            continue
        path = route.path.replace("{", "").replace("}", "")
        for method in route.methods - {"HEAD", "OPTIONS"}:
            reply = client.request(method, path)
            assert reply.status_code == 401, f"{method} {route.path} answered {reply.status_code}"
            assert reply.json()["error"]["code"] == "unauthorized"
            checked += 1
    assert checked > 20


def test_argon2id_hash_and_verify() -> None:
    encoded = accounts.hash_password(PASSWORD)
    assert encoded.startswith("$argon2id$")
    assert accounts.verify_password(encoded, PASSWORD)
    assert not accounts.verify_password(encoded, PASSWORD + "x")
    assert not accounts.verify_password("not-a-hash", PASSWORD)


def test_bootstrap_owner_signs_in_with_the_api_token(db, client: TestClient) -> None:
    assert accounts.ensure_bootstrap_admin(db) is True
    assert accounts.ensure_bootstrap_admin(db) is False
    reply = _login(client, None, settings.api_token)
    assert reply.status_code == 200
    assert reply.json()["user"]["role"] == "owner"
    headers = {"Authorization": "Bearer " + reply.json()["access_token"]}
    assert client.get("/api/auth/me", headers=headers).json()["email"] == settings.bootstrap_admin_email


def test_wrong_password_and_unknown_user_are_rejected_and_audited(db, client: TestClient) -> None:
    _make_user(db, "known@example.test", "viewer")
    assert _login(client, "known@example.test", "wrong-password-value").status_code == 401
    assert _login(client, "nobody@example.test").status_code == 401
    with session_scope() as audit_db:
        failures = audit_db.scalars(select(AuditLog).where(AuditLog.action == "auth.login",
                                                           AuditLog.outcome == "failure")).all()
    assert {"known@example.test", "nobody@example.test"} <= {row.target for row in failures}


def test_logout_revokes_the_session(db, client: TestClient) -> None:
    _make_user(db, "out@example.test", "viewer")
    headers = _bearer(client, "out@example.test")
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_idle_expiry_and_sliding_extension(db) -> None:
    user = _make_user(db, "idle@example.test", "viewer")
    start = utcnow()
    token, _ = sessions.issue(db, user, now=start)
    assert sessions.resolve(db, token, now=start + timedelta(minutes=29)) is not None
    assert sessions.resolve(db, token, now=start + timedelta(minutes=58)) is not None
    assert sessions.resolve(db, token, now=start + timedelta(minutes=89)) is None


def test_absolute_expiry_ends_an_active_session(db, monkeypatch: pytest.MonkeyPatch) -> None:
    user = _make_user(db, "abs@example.test", "viewer")
    monkeypatch.setattr(settings, "session_absolute_hours", -1)
    token, _ = sessions.issue(db, user)
    assert sessions.resolve(db, token) is None


def test_defaults_match_the_requirement() -> None:
    assert settings.session_idle_minutes == 30
    assert settings.session_absolute_hours == 12


def test_tampered_and_foreign_tokens_are_rejected(db) -> None:
    user = _make_user(db, "tamper@example.test", "viewer")
    token, _ = sessions.issue(db, user)
    assert sessions.resolve(db, token[:-2] + "xx") is None
    assert sessions.resolve(db, "") is None
    assert sessions.resolve(db, None) is None
    row = db.scalar(select(UserSession).where(UserSession.user_id == user.id))
    row.token_hash = "0" * 64
    db.commit()
    assert sessions.resolve(db, token) is None


def test_deactivated_user_loses_access(db, client: TestClient) -> None:
    user = _make_user(db, "gone@example.test", "viewer")
    headers = _bearer(client, "gone@example.test")
    user.is_active = False
    db.commit()
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    assert _login(client, "gone@example.test").status_code == 401


def test_viewer_can_read_but_a_write_is_forbidden_and_audited(db, client: TestClient) -> None:
    viewer = _make_user(db, "view@example.test", "viewer")
    headers = _bearer(client, "view@example.test")
    assert client.get("/api/projects", headers=headers).status_code == 200
    denied = client.post("/api/tasks", headers=headers, json={})
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "forbidden"
    entries = _denials("POST /api/tasks")
    assert any(e.actor_user_id == viewer.id and e.outcome == "denied" for e in entries)


def test_admin_routes_need_an_admin(db, client: TestClient) -> None:
    _make_user(db, "maint@example.test", "maintainer")
    _make_user(db, "boss@example.test", "admin")
    assert client.get("/api/users", headers=_bearer(client, "maint@example.test")).status_code == 403
    assert client.get("/api/audit", headers=_bearer(client, "maint@example.test")).status_code == 403
    assert client.get("/api/users", headers=_bearer(client, "boss@example.test")).status_code == 200


def test_project_membership_is_enforced_centrally(db, client: TestClient) -> None:
    db.add(Project(id="auth-a", name="A", root_path="/projects/a"))
    db.add(Project(id="auth-b", name="B", root_path="/projects/b"))
    db.commit()
    user = _make_user(db, "member@example.test", "viewer")
    boss = _make_user(db, "root@example.test", "owner")
    boss_headers = _bearer(client, "root@example.test")
    grant = client.put(f"/api/users/{user.id}/memberships/auth-a", headers=boss_headers,
                       json={"role": "viewer"})
    assert grant.status_code == 200 and grant.json()["role"] == "viewer"
    headers = _bearer(client, "member@example.test")
    assert client.get("/api/projects/auth-a", headers=headers).status_code == 200
    assert client.get("/api/projects/auth-b", headers=headers).status_code == 403
    assert client.get("/api/tasks?project_id=auth-b", headers=headers).status_code == 403
    assert client.patch("/api/projects/auth-a", headers=headers, json={"name": "x"}).status_code == 403
    assert db.get(ProjectMembership, ("auth-a", user.id)).role == "viewer"
    assert client.get("/api/projects/auth-b", headers=boss_headers).status_code == 200
    assert boss.role == "owner"


def test_only_an_owner_can_create_an_owner(db, client: TestClient) -> None:
    _make_user(db, "adm@example.test", "admin")
    headers = _bearer(client, "adm@example.test")
    body = {"email": "new@example.test", "password": PASSWORD, "role": "owner"}
    assert client.post("/api/users", headers=headers, json=body).status_code == 403
    body["role"] = "maintainer"
    assert client.post("/api/users", headers=headers, json=body).status_code == 201


def test_duplicate_email_conflicts(db) -> None:
    _make_user(db, "dup@example.test", "viewer")
    with pytest.raises(Exception) as caught:
        _make_user(db, "DUP@example.test", "viewer")
    assert getattr(caught.value, "status_code", None) == 409


def test_legacy_service_token_still_authenticates_internal_callers(client: TestClient) -> None:
    reply = client.get("/api/projects", headers={"x-loom-token": settings.api_token})
    assert reply.status_code == 200
    assert client.get("/api/projects", headers={"x-loom-token": "wrong-token-value-xx"}).status_code == 401


@given(role=st.sampled_from(policy.ROLES), required=st.sampled_from(policy.ROLES))
def test_global_role_decision_follows_rank(role: str, required: str) -> None:
    assert policy.is_allowed(role, None, None, required) == (policy.RANK[role] >= policy.RANK[required])


@given(member=st.one_of(st.none(), st.sampled_from(policy.ROLES)), required=st.sampled_from(policy.ROLES))
def test_non_admin_without_membership_is_always_denied_on_a_project(member: str | None, required: str) -> None:
    allowed = policy.is_allowed("viewer", member, "p1", required)
    assert allowed == (member is not None and policy.RANK[member] >= policy.RANK[required])


def test_required_role_table() -> None:
    assert policy.required_role("GET", "/api/tasks") == "viewer"
    assert policy.required_role("POST", "/api/tasks") == "maintainer"
    assert policy.required_role("DELETE", "/api/projects/p1") == "admin"
    assert policy.required_role("POST", "/api/projects") == "admin"
    assert policy.required_role("POST", "/api/system/kill-switch/activate") == "admin"
    assert policy.required_role("GET", "/api/system/kill-switch") == "admin"
    assert policy.required_role("POST", "/api/auth/logout") == "viewer"
    assert policy.project_id_from("/api/projects/p1/context", None) == "p1"
    assert policy.project_id_from("/api/tasks", "p2") == "p2"

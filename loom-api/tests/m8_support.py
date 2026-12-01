"""Shared setup for the M8 backend route tests: an admin, a member of one project and two projects."""
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import delete

from lib.db import SessionLocal
from main import app
from models.agent import Agent
from models.comms import Event, Message
from models.coordination import KillSwitchState
from models.credential import Credential
from models.identity import User
from models.project import Project
from rbac import accounts

PASSWORD = "correct-horse-battery"
PROJECT_A = "m8-alpha"
PROJECT_B = "m8-beta"
PROJECTS = (PROJECT_A, PROJECT_B)


@dataclass
class Bed:
    """A running app with an admin session, a viewer who maintains project A only, and both projects."""

    client: TestClient
    admin: dict[str, str]
    member: dict[str, str]
    roots: dict[str, Path]


def _login(client: TestClient, email: str) -> dict[str, str]:
    reply = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert reply.status_code == 200, reply.text
    return {"Authorization": "Bearer " + reply.json()["access_token"]}


def _wipe(session) -> None:
    session.rollback()
    session.execute(delete(Agent).where(Agent.id.like("m8-%")))
    session.execute(delete(KillSwitchState).where(KillSwitchState.scope_id.like("m8-%")))
    session.execute(delete(Event).where(Event.project_id.in_(PROJECTS)))
    session.execute(delete(Message).where(Message.project_id.in_(PROJECTS)))
    session.execute(delete(Credential).where(Credential.provider.like("m8-%")))
    session.execute(delete(User))
    session.execute(delete(Project).where(Project.id.in_(PROJECTS)))
    session.commit()


@contextmanager
def make_bed(tmp_path: Path) -> Iterator[Bed]:
    """Create users and two projects rooted in `tmp_path`, and remove them afterwards."""
    session = SessionLocal()
    _wipe(session)
    admin = accounts.create_user(session, email="m8-admin@example.com", password=PASSWORD, role="admin")
    member = accounts.create_user(session, email="m8-member@example.com", password=PASSWORD, role="viewer")
    client = TestClient(app)
    admin_headers = _login(client, "m8-admin@example.com")
    roots = {}
    for project_id in PROJECTS:
        roots[project_id] = tmp_path / project_id
        roots[project_id].mkdir()
        body = {"id": project_id, "name": project_id, "root_path": str(roots[project_id])}
        assert client.post("/api/projects", json=body, headers=admin_headers).status_code == 201
    accounts.set_membership(session, member.id, PROJECT_A, "maintainer")
    try:
        yield Bed(client, admin_headers, _login(client, "m8-member@example.com"), roots)
    finally:
        _wipe(session)
        session.close()

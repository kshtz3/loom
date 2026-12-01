"""Server-side credential resolution for the gateway: narrow service auth, pool scoping, failover, no leaks."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from config import settings
from credentials import service
from lib.auth import GATEWAY_HEADER
from lib.db import SessionLocal
from main import app
from models.audit_log import AuditLog
from models.comms import Event
from models.project import Project

KEY = "test-key-A-0123456789abcdef"
GATEWAY_TOKEN = "gateway-token-0123456789abcdef"
PATH = "/api/internal/gateway/credential"
PROJECT = "gw-proj"
OTHER = "gw-other"
SECRET_A = "sk-nvidia-AAAA-0123456789"
SECRET_B = "sk-nvidia-BBBB-0123456789"
SECRET_OUTSIDE = "sk-nvidia-ZZZZ-0123456789"
TABLES = "credential_usage, credential_pool_members, credential_pools, credentials"


@pytest.fixture(autouse=True)
def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "encryption_key", KEY)
    monkeypatch.setattr(settings, "gateway_token", GATEWAY_TOKEN)


@pytest.fixture
def world():
    with SessionLocal() as db:
        db.execute(text(f"TRUNCATE {TABLES} CASCADE"))
        for pid in (PROJECT, OTHER):
            if db.get(Project, pid) is None:
                db.add(Project(id=pid, name=pid, root_path=f"/projects/{pid}"))
        db.commit()
        a = service.create_credential(db, "nvidia", SECRET_A, {})["id"]
        b = service.create_credential(db, "nvidia", SECRET_B, {})["id"]
        outside = service.create_credential(db, "nvidia", SECRET_OUTSIDE, {})["id"]
        pool = service.create_pool(db, PROJECT, "main")["id"]
        service.bind(db, pool, a)
        service.bind(db, pool, b)
        yield {"a": a, "b": b, "outside": outside, "pool": pool, "db": db}
        db.execute(text(f"TRUNCATE {TABLES} CASCADE"))
        db.commit()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _resolve(client: TestClient, exclude: list[str] | None = None, project: str = PROJECT, provider: str = "nvidia"):
    return client.post(PATH, json={"project_id": project, "provider": provider, "exclude": exclude or []},
                       headers={GATEWAY_HEADER: GATEWAY_TOKEN})


def test_resolves_a_pool_credential_with_secret_and_no_store(world, client) -> None:
    reply = _resolve(client)
    body = reply.json()["credential"]
    assert reply.status_code == 200 and reply.headers["cache-control"] == "no-store"
    assert body["credential_id"] in (world["a"], world["b"]) and body["secret"] in (SECRET_A, SECRET_B)


def test_failover_excludes_failed_credential_and_audits_without_secret(world, client) -> None:
    first = _resolve(client).json()["credential"]["credential_id"]
    second = _resolve(client, [first]).json()["credential"]
    assert second["credential_id"] not in (first, world["outside"])
    with SessionLocal() as db:
        targets = list(db.scalars(select(AuditLog.target).where(AuditLog.action == "credential.failover")))
    assert targets and not any(s in t for t in targets for s in (SECRET_A, SECRET_B))


def test_exhausted_pool_returns_none_and_notifies_operator(world, client) -> None:
    both = [world["a"], world["b"]]
    assert _resolve(client, both).json() == {"credential": None}
    with SessionLocal() as db:
        kinds = list(db.scalars(select(Event.kind).where(Event.project_id == PROJECT)))
    assert "credential.pool_exhausted" in kinds


def test_never_uses_a_credential_outside_the_project_pool(world, client) -> None:
    assert _resolve(client, project=OTHER).json() == {"credential": None}


def test_revoke_and_rotate_apply_on_the_next_call(world, client) -> None:
    service.unbind(world["db"], world["pool"], world["b"])
    service.replace_secret(world["db"], world["a"], "sk-nvidia-NEW0-0123456789")
    assert _resolve(client).json()["credential"]["secret"] == "sk-nvidia-NEW0-0123456789"
    service.delete_credential(world["db"], world["a"])
    assert _resolve(client).json() == {"credential": None}


def test_only_the_gateway_token_may_call_the_internal_route(world, client, monkeypatch) -> None:
    body = {"project_id": PROJECT, "provider": "nvidia"}
    assert client.post(PATH, json=body).status_code == 401
    assert client.post(PATH, json=body, headers={"x-loom-token": settings.api_token}).status_code == 401
    assert client.post(PATH, json=body, headers={GATEWAY_HEADER: "wrong-token-0123456789"}).status_code == 401
    monkeypatch.setattr(settings, "gateway_token", "")
    assert client.post(PATH, json=body, headers={GATEWAY_HEADER: ""}).status_code == 401


def test_gateway_token_is_limited_to_its_routes(client) -> None:
    headers = {GATEWAY_HEADER: GATEWAY_TOKEN}
    assert client.get("/api/credentials", headers=headers).status_code == 401
    assert client.get("/api/projects", headers=headers).status_code == 401
    assert client.post("/api/usage/check", json={"project_id": PROJECT}, headers=headers).status_code == 200

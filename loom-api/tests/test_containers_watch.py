"""Container watch (health restart, crash releases Claim) and the container routes, on a real Docker engine.

**Validates: Requirements 6.3, 6.4, 6.5**
"""
import asyncio
import time
import uuid

import pytest
import redis
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from config import settings
from containers import service, watch
from containers.engine import EngineUnavailable
from lib.db import SessionLocal, session_scope
from lib.leases import LeaseStore
from main import app
from models.agent import Agent
from models.comms import Event
from models.identity import User
from models.project import Project, ProjectAgent
from models.work import Task
from profiles import store, workspace_config
from rbac import accounts
from routers import containers as routes
from services import claims
from tests.containers_support import IMAGE, PROFILE, SLEEP, make_bed

PASSWORD = "correct-horse-battery"
EMAIL = "ctr-admin@example.com"


@pytest.fixture
def bed():
    bed = make_bed()
    try:
        with session_scope() as db:
            db.add(Project(id=bed.project, name="Containers", root_path=f"/projects/{bed.project}"))
            db.add(Agent(id=f"ag-{bed.project}", display_name="Claimer", runtime="ide_panel"))
            db.flush()
            db.add(ProjectAgent(project_id=bed.project, agent_id=f"ag-{bed.project}"))
        yield bed
    finally:
        bed.cleanup()
        with session_scope() as db:
            db.execute(delete(Event).where(Event.project_id == bed.project))
            db.execute(delete(Project).where(Project.id == bed.project))
            db.execute(delete(Agent).where(Agent.id == f"ag-{bed.project}"))


@pytest.fixture
def lease_store():
    client = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=2)
    yield LeaseStore(client)
    client.close()


def _claimed_task(bed, store) -> str:
    task_id = "t-" + uuid.uuid4().hex[:10]
    with session_scope() as db:
        db.add(Task(id=task_id, project_id=bed.project, title="Work item", status="ready", touches=["src/x"]))
    with session_scope() as db:
        claims.claim(db, task_id, f"ag-{bed.project}", store)
    return task_id


def _wait(check, seconds: float = 20.0) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.4)
    raise AssertionError("condition not reached in time")


def _status(task_id: str) -> str:
    with session_scope() as db:
        return db.get(Task, task_id).status


def _sweep(bed) -> watch.SweepResult:
    with session_scope() as db:
        return watch.sweep(db, bed.manager)


def _event_kinds(bed) -> list[str]:
    with session_scope() as db:
        return list(db.scalars(select(Event.kind).where(Event.project_id == bed.project).order_by(Event.id)))


def test_unexpected_exit_releases_the_claim_and_returns_the_task_to_ready(bed, lease_store):
    task_id = _claimed_task(bed, lease_store)
    assert _status(task_id) == "running" and lease_store.holder(f"task:{task_id}")
    crashed = bed.labelled(task_id, command=["sh", "-c", "exit 3"])
    _wait(lambda: crashed.reload() or crashed.status == "exited")
    first = _sweep(bed)
    assert first.released == [task_id] and first.errors == 0
    assert _status(task_id) == "ready" and lease_store.holder(f"task:{task_id}") is None
    assert _event_kinds(bed).count("container.exited") == 1
    assert _sweep(bed).released == [] and _event_kinds(bed).count("container.exited") == 1


def test_a_stop_by_loom_does_not_release_the_claim(bed, lease_store):
    task_id = _claimed_task(bed, lease_store)
    container = bed.labelled(task_id, command=SLEEP)
    bed.manager.stop(bed.project, container.id, timeout=1)
    result = _sweep(bed)
    assert result.released == [] and _status(task_id) == "running"
    assert "container.exited" not in _event_kinds(bed)


def test_three_failed_health_checks_restart_the_container_and_record_an_event(bed):
    container = bed.labelled("t1", command=SLEEP, healthcheck={
        "test": ["CMD-SHELL", "exit 1"], "interval": 1_000_000_000, "timeout": 1_000_000_000, "retries": 1})

    def failing() -> bool:
        container.reload()
        return container.attrs["State"].get("Health", {}).get("FailingStreak", 0) >= watch.HEALTH_FAILURE_LIMIT

    _wait(failing)
    result = _sweep(bed)
    assert result.restarted == [container.id] and "container.health_restart" in _event_kinds(bed)
    container.reload()
    assert container.status == "running"


def test_the_watch_never_touches_containers_without_loom_labels(bed):
    plain = bed.client.containers.run(IMAGE, ["sh", "-c", "exit 1"], detach=True,
                                      name=f"loomtest-plain-{uuid.uuid4().hex[:6]}")
    bed.extra_ids.append(plain.id)
    _wait(lambda: plain.reload() or plain.status == "exited")
    assert plain.id not in {v["id"] for v in bed.manager.list_all()}
    assert _sweep(bed).errors == 0 and _event_kinds(bed) == []
    plain.reload()
    assert plain.status == "exited"


def test_a_missing_engine_is_reported_without_raising(monkeypatch):
    def broken(_host):
        raise EngineUnavailable("down")

    monkeypatch.setattr(service, "manager_factory", broken)
    with session_scope() as db:
        assert service.run_watch(db) == "docker unavailable: docker_unavailable"


@pytest.fixture
def api(bed, monkeypatch):
    monkeypatch.setattr(service, "manager_factory", lambda _host: bed.manager)
    with session_scope() as db:
        db.execute(delete(User).where(User.email == EMAIL))
        accounts.create_user(db, email=EMAIL, password=PASSWORD, role="admin")
        mine = store.create_profile(db, name="busybox", project_id=bed.project,
                                    values={**{k: PROFILE[k] for k in ("image", "cpu_limit", "memory_limit_mb")},
                                            "disk_limit_mb": 64})
        workspace_config.save_config(db, bed.project, mine["id"])
    client = TestClient(app)
    token = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()["access_token"]
    yield client, {"Authorization": f"Bearer {token}"}
    with session_scope() as db:
        db.execute(delete(User).where(User.email == EMAIL))


def test_container_routes_run_the_whole_lifecycle(api, bed):
    client, headers = api
    base = f"/api/projects/{bed.project}/containers"
    assert client.get(base).status_code == 401
    body = {"task_id": "t1", "worktree": "tasks/t1", "command": SLEEP}
    created = client.post(base, json=body, headers=headers)
    assert created.status_code == 201, created.text
    view = created.json()
    assert view["config_version"] == 1 and view["limits"]["memory_mb"] == 64 and view["project_id"] == bed.project
    url = f"{base}/{view['id']}"
    assert [c["id"] for c in client.get(base, headers=headers).json()] == [view["id"]]
    assert client.post(f"{url}/start", headers=headers).json()["status"] == "running"
    assert client.get(url, headers=headers).json()["limits"]["cpu"] == 0.5
    assert "logs" in client.get(f"{url}/logs", headers=headers).json()
    assert client.get(f"{url}/stats", headers=headers).json()["memory_limit_bytes"] == 64 * 1024 * 1024
    assert client.post(f"{url}/explode", headers=headers).status_code == 422
    assert client.post(f"{url}/stop", headers=headers).json()["status"] == "exited"
    rebuilt = client.post(f"{url}/rebuild", headers=headers).json()
    assert rebuilt["id"] != view["id"] and rebuilt["subpath"] == view["subpath"]
    assert client.delete(f"{base}/{rebuilt['id']}", headers=headers).status_code == 204
    assert client.get(base, headers=headers).json() == []
    kinds = _event_kinds(bed)
    assert {"container.created", "container.start", "container.stop", "container.rebuild", "container.destroyed"} <= set(kinds)


def test_routes_refuse_unlabelled_containers_and_bad_requests(api, bed):
    client, headers = api
    base = f"/api/projects/{bed.project}/containers"
    plain = bed.client.containers.run(IMAGE, SLEEP, detach=True, name=f"loomtest-plain-{uuid.uuid4().hex[:6]}")
    bed.extra_ids.append(plain.id)
    for method, suffix in (("get", ""), ("post", "/stop"), ("post", "/restart"), ("delete", "")):
        assert getattr(client, method)(f"{base}/{plain.id}{suffix}", headers=headers).status_code == 403
    plain.reload()
    assert plain.status == "running"
    bad = client.post(base, json={"task_id": "t1", "worktree": "../other"}, headers=headers)
    assert bad.status_code == 422 and bad.json()["error"]["field"] == "path"


def _frames(bed, factory, count: int) -> tuple[list[str], list[float]]:
    async def collect():
        with SessionLocal() as db:
            response = factory(db)
        stamps, frames = [], []
        iterator = response.body_iterator
        try:
            while len(frames) < count:
                chunk = await asyncio.wait_for(iterator.__anext__(), timeout=30)
                text = chunk if isinstance(chunk, str) else chunk.decode()
                if text.startswith("event:"):
                    frames.append(text)
                    stamps.append(time.monotonic())
        finally:
            await iterator.aclose()
        return frames, stamps
    return asyncio.run(collect())


def test_stats_stream_refreshes_at_least_every_five_seconds(api, bed):
    view = bed.manager.create(bed.project, PROFILE, bed.request())
    bed.manager.start(bed.project, view["id"])
    frames, stamps = _frames(bed, lambda db: routes.stream_stats(bed.project, view["id"], db), 3)
    assert all(f.startswith("event: stats") for f in frames)
    assert all(later - earlier <= 5.0 for earlier, later in zip(stamps, stamps[1:]))


def test_log_stream_delivers_container_output(api, bed):
    container = bed.labelled("t1", command=["sh", "-c", "echo hello-from-sandbox"])
    frames, _ = _frames(bed, lambda db: routes.stream_logs(bed.project, container.id, 10, db), 1)
    assert "hello-from-sandbox" in frames[0] and frames[0].startswith("event: log")

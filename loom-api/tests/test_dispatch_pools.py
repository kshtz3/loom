"""Tests for Task 8.10: credential-segregated pools wired into dispatch."""
import pytest
from sqlalchemy import select, text

from config import settings
from credentials import resolve, service
from lib.db import SessionLocal
from lib.timeutil import utcnow
from models.agent import Agent
from models.comms import Event
from models.project import Project, ProjectAgent
from models.work import Task
from orchestrator import dispatcher

KEY = "test-key-dispatch-0123456789ab"
PROJ_A = "disp-pool-a"
PROJ_B = "disp-pool-b"
TABLES = (
    "events, agent_messages, attempts, runs, tasks, "
    "credential_usage, credential_pool_members, credential_pools, credentials, "
    "project_agents, agents, projects"
)


@pytest.fixture(autouse=True)
def _enc_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "encryption_key", KEY)


@pytest.fixture
def db():
    s = SessionLocal()
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.add(Project(id=PROJ_A, name="Disp A", root_path="/projects/disp-a"))
    s.add(Project(id=PROJ_B, name="Disp B", root_path="/projects/disp-b"))
    s.commit()
    yield s
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.commit()
    s.close()


def _seed_agent(s, agent_id: str, project_id: str, pool_id: str | None) -> Agent:
    agent = Agent(
        id=agent_id,
        display_name=agent_id,
        runtime="ide_panel",
        accepting_work=True,
        state="connected",
        last_heartbeat=utcnow(),
        credential_pool_id=pool_id,
    )
    s.add(agent)
    s.add(ProjectAgent(project_id=project_id, agent_id=agent_id))
    s.flush()
    return agent


def _seed_task(s, task_id: str, project_id: str) -> Task:
    task = Task(id=task_id, project_id=project_id, title="Test task", status="ready")
    s.add(task)
    s.flush()
    return task


def test_dispatch_allows_agent_with_pool_headroom(db) -> None:
    cred = service.create_credential(db, "openai", "sk-headroom-123456", {"request_limit": 5})
    pool = service.create_pool(db, PROJ_A, "pool-ok")
    service.bind(db, pool["id"], cred["id"])
    _seed_agent(db, "ag-ok", PROJ_A, pool["id"])
    task = _seed_task(db, "tk-ok", PROJ_A)
    db.commit()

    proj = db.get(Project, PROJ_A)
    started, assigned, boxed = dispatcher.dispatch_project(db, proj, headless_free=0)
    db.commit()

    assert (started, assigned, boxed) == (0, 1, 0)
    assert db.get(Task, task.id).status == "claimed"


def test_dispatch_queues_and_notifies_when_pool_exhausted_without_fallthrough(db) -> None:
    cred_exhausted = service.create_credential(db, "openai", "sk-empty-123456", {"request_limit": 1})
    service.record_usage(db, cred_exhausted["id"], requests=1)
    pool_empty = service.create_pool(db, PROJ_A, "pool-empty")
    service.bind(db, pool_empty["id"], cred_exhausted["id"])

    # Second pool in the same project HAS headroom -- dispatcher must NEVER fall through to it.
    cred_other = service.create_credential(db, "openai", "sk-other-123456", {"request_limit": 10})
    pool_other = service.create_pool(db, PROJ_A, "pool-other")
    service.bind(db, pool_other["id"], cred_other["id"])

    _seed_agent(db, "ag-empty", PROJ_A, pool_empty["id"])
    task = _seed_task(db, "tk-wait", PROJ_A)
    db.commit()

    proj = db.get(Project, PROJ_A)
    started, assigned, boxed = dispatcher.dispatch_project(db, proj, headless_free=0)
    db.commit()

    assert (started, assigned, boxed) == (0, 0, 0)
    assert db.get(Task, task.id).status == "ready"
    ev = db.scalars(
        select(Event).where(Event.project_id == PROJ_A, Event.kind == resolve.EXHAUSTED_EVENT)
    ).all()
    assert len(ev) == 1
    assert ev[0].data["pool_id"] == pool_empty["id"]


def test_dispatch_rejects_cross_project_pool(db) -> None:
    cred = service.create_credential(db, "openai", "sk-cross-123456", {"request_limit": 10})
    pool_b = service.create_pool(db, PROJ_B, "pool-b")
    service.bind(db, pool_b["id"], cred["id"])

    _seed_agent(db, "ag-cross", PROJ_A, pool_b["id"])
    task = _seed_task(db, "tk-cross", PROJ_A)
    db.commit()

    proj = db.get(Project, PROJ_A)
    started, assigned, boxed = dispatcher.dispatch_project(db, proj, headless_free=0)
    db.commit()

    assert (started, assigned, boxed) == (0, 0, 0)
    assert db.get(Task, task.id).status == "ready"

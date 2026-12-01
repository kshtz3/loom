"""Coordination against the real Postgres and Valkey: lock atomicity, in-flight planning markers, sub-task scope.

**Validates: Requirements 8.3, 8.4, 8.5, 8.6, 9.3, 9.6, 11.3**
"""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
import redis
from sqlalchemy import delete

from config import settings
from lib.db import session_scope
from lib.leases import LeaseStore
from lib.timeutil import utcnow
from models.agent import Agent
from models.coordination import WorkflowCheckpoint
from models.project import Project, ProjectAgent
from models.work import Mission, Task
from orchestrator import plan_flow
from services import claims, scope_plan
from workflow import checkpoints

PROJECT = "coord-int"
INFERENCE_SECONDS = 3600
ROUNDS = 25


@pytest.fixture()
def store():
    client = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=2)
    yield LeaseStore(client)
    client.close()


@pytest.fixture()
def world():
    suffix = uuid.uuid4().hex[:6]
    agents = {"a": f"ia-{suffix}", "b": f"ib-{suffix}"}
    with session_scope() as db:
        db.execute(delete(Project).where(Project.id == PROJECT))
        db.add(Project(id=PROJECT, name="Coordination", root_path="/projects/coord", status="active"))
        db.flush()
        for key, agent_id in agents.items():
            db.add(Agent(id=agent_id, display_name=f"Agent {key}", runtime="ide_panel"))
        db.flush()
        for agent_id in agents.values():
            db.add(ProjectAgent(project_id=PROJECT, agent_id=agent_id))
    yield agents
    with session_scope() as db:
        db.execute(delete(WorkflowCheckpoint).where(WorkflowCheckpoint.workflow_key.like("ci-%")))
        db.execute(delete(Project).where(Project.id == PROJECT))
        db.execute(delete(Agent).where(Agent.id.in_(agents.values())))


def _task(task_id: str, status: str = "ready", **fields) -> str:
    with session_scope() as db:
        db.add(Task(id=task_id, project_id=PROJECT, title="Work item", status=status, acceptance=[], **fields))
    return task_id


def test_parallel_renew_and_release_never_resurrect_the_lock(store) -> None:
    for _ in range(ROUNDS):
        name = "test-" + uuid.uuid4().hex
        lease = store.acquire(name, 5000)
        assert lease is not None
        with ThreadPoolExecutor(max_workers=8) as pool:
            renewals = [pool.submit(store.renew, lease) for _ in range(6)]
            release = pool.submit(store.release, lease)
            outcomes = [job.result() for job in renewals]
        assert release.result() is True
        assert store.holder(name) is None
        assert store.renew(lease) is False, "a renew after the release must not recreate the lock"
        assert all(isinstance(done, bool) for done in outcomes)


def test_only_the_holder_token_can_release_under_parallel_contention(store) -> None:
    name = "test-" + uuid.uuid4().hex
    lease = store.acquire(name, 5000)
    strangers = [type(lease)(name, f"not-the-holder-{i}", 0, 5000) for i in range(6)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        stranger_jobs = [pool.submit(store.release, other) for other in strangers]
        holder_job = pool.submit(store.release, lease)
        assert [job.result() for job in stranger_jobs] == [False] * len(strangers)
        assert holder_job.result() is True
    assert store.holder(name) is None


def test_planning_marker_stays_in_flight_for_a_3600_second_inference(world) -> None:
    with session_scope() as db:
        db.add(Mission(id="ci-m1", project_id=PROJECT, goal="Plan a very long inference", status="planning"))
        db.flush()
        picked = plan_flow.begin(db, INFERENCE_SECONDS)
        assert picked is not None
        mission, kind = picked
        started = utcnow().timestamp()
        assert plan_flow._marker_in_flight(db, mission, kind, started + INFERENCE_SECONDS) is True
        assert plan_flow.begin(db, INFERENCE_SECONDS) is None, "a second tick must not plan the mission again"
        past_deadline = started + INFERENCE_SECONDS + plan_flow.LEASE_MARGIN_SECONDS + 5
        assert plan_flow._marker_in_flight(db, mission, kind, past_deadline) is False
        assert checkpoints.get_step(db, checkpoints.MISSION, mission.id, f"{kind}:0:started") is not None


def test_subtask_on_parent_scope_never_deadlocks_with_its_parent(world, store) -> None:
    parent = _task("ci-parent", touches=["src/shared"])
    child = _task("ci-child", parent_id=parent, touches=["src/shared"])
    with session_scope() as db:
        current = scope_plan.plan(db, PROJECT)
        assert current is not None
        assert current.waiting_on(child) == [] and current.waiting_on(parent) == []
    with session_scope() as db:
        assert claims.claim(db, child, world["a"], store)["status"] == "running"
    with session_scope() as db:
        claims.release(db, child, store)
        db.get(Task, child).status = "done"
    with session_scope() as db:
        assert claims.claim(db, parent, world["b"], store)["status"] == "running"
        claims.release(db, parent, store)

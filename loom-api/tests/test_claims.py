"""Claim service against the real Postgres and Valkey: exclusivity, attempts (D-01), cancel (D-02), scope wiring.

**Validates: Requirements 8.3, 8.4, 8.5, 8.6, 8.8**
"""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
import redis
from hypothesis import given, strategies as st
from sqlalchemy import delete, select

from config import settings
from lib.db import session_scope
from lib.exceptions import ConflictError, ScopeViolation
from lib.leases import LeaseStore
from models.agent import Agent
from models.comms import Message
from models.coordination import Attempt, Claim
from models.project import Project, ProjectAgent
from models.run import Run
from models.work import Task
from orchestrator import lifecycle
from services import agents, claims, runs, scope_plan, tasks

PROJECT = "claims-svc"


@pytest.fixture()
def store():
    client = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=2)
    yield LeaseStore(client)
    client.close()


@pytest.fixture()
def world():
    suffix = uuid.uuid4().hex[:6]
    ids = {"a": f"ca-{suffix}", "b": f"cb-{suffix}", "cli": f"cc-{suffix}", "out": f"co-{suffix}"}
    with session_scope() as db:
        db.execute(delete(Project).where(Project.id == PROJECT))
        db.add(Project(id=PROJECT, name="Claims", root_path="/projects/claims"))
        db.flush()
        for key, agent_id in ids.items():
            runtime = "cline_cli" if key == "cli" else "ide_panel"
            db.add(Agent(id=agent_id, display_name=f"Agent {key}", runtime=runtime))
        db.flush()
        for key in ("a", "b", "cli"):
            db.add(ProjectAgent(project_id=PROJECT, agent_id=ids[key]))
    yield ids
    with session_scope() as db:
        db.execute(delete(Message).where(Message.project_id == PROJECT))
        db.execute(delete(Project).where(Project.id == PROJECT))
        db.execute(delete(Agent).where(Agent.id.in_(ids.values())))


def _task(status: str = "ready", **fields) -> str:
    task_id = "t-" + uuid.uuid4().hex[:10]
    fields.setdefault("touches", ["src/x"])
    with session_scope() as db:
        db.add(Task(id=task_id, project_id=PROJECT, title="Work item", status=status, **fields))
    return task_id


def _row(task_id: str) -> Task:
    with session_scope() as db:
        row = db.get(Task, task_id)
        db.expunge(row)
        return row


@given(st.sampled_from(["backlog", "ready", "claimed", "running", "done"]),
       st.sampled_from([None, "x", "y"]), st.booleans())
def test_decide_claim_grants_only_open_unleased_unassigned_to_others(status, assigned, held):
    reason = claims.decide_claim(status, assigned, "x", held)
    grant = status in ("ready", "claimed") and assigned in (None, "x") and not held
    assert (reason is None) == grant
    assert reason is None or reason in claims.CONFLICTS


def test_claim_grants_lease_attempt_and_fence(world, store):
    task_id = _task()
    with session_scope() as db:
        result = claims.claim(db, task_id, world["a"], store)
    assert result["status"] == "running" and result["attempts"] == 1
    assert result["fence"] >= 1 and store.holder(f"task:{task_id}") == result["lease_token"]
    with session_scope() as db:
        assert db.scalar(select(Claim.lease_token).where(Claim.task_id == task_id)) == result["lease_token"]
        attempt = db.scalar(select(Attempt).where(Attempt.task_id == task_id))
        assert attempt.retry_counted and attempt.ended_at is None
    with session_scope() as db:
        assert claims.release(db, task_id, store) == 1
    assert store.holder(f"task:{task_id}") is None


def test_exactly_one_of_concurrent_claims_wins(world, store):
    task_id = _task()

    def attempt(agent_id: str):
        try:
            with session_scope() as db:
                return claims.claim(db, task_id, agent_id, store)["assigned_agent_id"]
        except ConflictError as err:
            return err

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [world["a"], world["b"]]))
    winners = [r for r in results if isinstance(r, str)]
    losers = [r for r in results if isinstance(r, ConflictError)]
    assert len(winners) == 1 and len(losers) == 1
    assert losers[0].code == "conflict" and losers[0].field == "task_id"
    assert _row(task_id).attempts == 1
    with session_scope() as db:
        claims.release(db, task_id, store)


def test_lease_held_elsewhere_blocks_claim(world, store):
    task_id = _task()
    foreign = store.acquire(f"task:{task_id}", 5000)
    with pytest.raises(ConflictError) as caught:
        with session_scope() as db:
            claims.claim(db, task_id, world["a"], store)
    assert "leased" in caught.value.message
    store.release(foreign)


def test_unauthorized_and_headless_agents_are_refused(world, store):
    task_id = _task()
    with pytest.raises(ScopeViolation):
        with session_scope() as db:
            claims.claim(db, task_id, world["out"], store)
    with pytest.raises(ScopeViolation):
        with session_scope() as db:
            claims.claim(db, task_id, world["cli"], store)
    assert _row(task_id).status == "ready"


def test_claim_on_missing_task_and_blocked_dependency(world, store):
    from lib.exceptions import NotFoundError

    with pytest.raises(NotFoundError):
        with session_scope() as db:
            claims.claim(db, "t-missing", world["a"], store)
    dep = _task("ready")
    blocked = _task(depends_on=[dep])
    with pytest.raises(ConflictError):
        with session_scope() as db:
            claims.claim(db, blocked, world["a"], store)


def test_unreachable_lease_store_grants_nothing(world):
    class Down:
        def holder(self, name):
            raise redis.ConnectionError("down")

    task_id = _task()
    with pytest.raises(claims.CoordinationUnavailable) as caught:
        with session_scope() as db:
            claims.claim(db, task_id, world["a"], Down())
    assert caught.value.status_code == 503 and caught.value.retryable
    assert _row(task_id).status == "ready"


def test_dispatched_task_consumes_one_attempt_per_claim(world, store):
    """D-01: dispatch counts the attempt, the agent's claim must not count it again."""
    task_id = _task()
    with session_scope() as db:
        task = db.get(Task, task_id)
        task.assigned_agent_id = world["a"]
        claims.begin_attempt(db, task, world["a"])
        tasks.set_status(db, task, "claimed", "orchestrator")
    with session_scope() as db:
        assert claims.claim(db, task_id, world["a"], store)["attempts"] == 1
    with session_scope() as db:
        claims.release(db, task_id, store)
        assigned = db.get(Task, task_id)
        lifecycle.after_implementation(db, assigned, "tool crashed", False, world["a"], counted=False)
        assert assigned.status == "ready" and assigned.attempts == 0
        row = db.scalar(select(Attempt).where(Attempt.task_id == task_id))
        assert row.retry_counted is False and row.ended_at is not None


def test_counted_failure_keeps_the_attempt(world, store):
    task_id = _task(max_attempts=3)
    with session_scope() as db:
        claims.claim(db, task_id, world["a"], store)
    with session_scope() as db:
        task = db.get(Task, task_id)
        lifecycle.after_implementation(db, task, "wrong output", False, world["a"])
        assert task.status == "ready" and task.attempts == 1
    assert store.holder(f"task:{task_id}") is None


def test_platform_failure_classification():
    assert lifecycle.platform_failure(Run(status="expired", finish_reason=""))
    assert lifecycle.platform_failure(Run(status="failed", finish_reason="tool_error"))
    assert not lifecycle.platform_failure(Run(status="failed", finish_reason="completed"))


@pytest.mark.parametrize("requeue,expected", [(False, "cancelled"), (True, "ready")])
def test_cancelling_a_run_settles_the_task_and_frees_the_lease(world, store, requeue, expected):
    """D-02: the task never stays claimed or running without a live lease."""
    task_id = _task()
    with session_scope() as db:
        claims.claim(db, task_id, world["a"], store)
        db.add(Run(id="r-" + uuid.uuid4().hex[:10], task_id=task_id, project_id=PROJECT, status="running",
                   prompt="p", cwd="/x"))
    with session_scope() as db:
        run_id = db.scalar(select(Run.id).where(Run.task_id == task_id))
        runs.cancel(db, run_id, requeue=requeue)
    row = _row(task_id)
    assert row.status == expected and row.assigned_agent_id is None and row.attempts == 0
    assert store.holder(f"task:{task_id}") is None
    with session_scope() as db:
        assert db.scalar(select(Attempt.retry_counted).where(Attempt.task_id == task_id)) is False


def test_cancelling_a_finished_run_changes_nothing(world):
    task_id = _task("done")
    with session_scope() as db:
        db.add(Run(id="r-" + uuid.uuid4().hex[:10], task_id=task_id, project_id=PROJECT, status="succeeded",
                   prompt="p", cwd="/x"))
    with session_scope() as db:
        run_id = db.scalar(select(Run.id).where(Run.task_id == task_id))
        assert runs.cancel(db, run_id)["status"] == "succeeded"
    assert _row(task_id).status == "done"


def test_task_cancel_and_agent_removal_release_the_lease(world, store):
    first, second = _task(touches=["src/one"]), _task(touches=["src/two"])
    with session_scope() as db:
        claims.claim(db, first, world["a"], store)
        claims.claim(db, second, world["b"], store)
    with session_scope() as db:
        tasks.cancel(db, first)
        agents.remove(db, world["b"])
    assert _row(first).status == "cancelled" and _row(second).status == "ready"
    assert _row(second).attempts == 0
    assert store.holder(f"task:{first}") is None and store.holder(f"task:{second}") is None


def test_progress_renews_the_lease_and_reports_loss(world, store):
    task_id = _task()
    with session_scope() as db:
        claims.claim(db, task_id, world["a"], store)
    with session_scope() as db:
        assert claims.heartbeat(db, task_id, world["a"], store)
        assert not claims.heartbeat(db, task_id, world["b"], store)
        assert tasks.progress(db, task_id, world["a"], "step")["status"] == "running"
        claims.release(db, task_id, store)
    with session_scope() as db:
        assert not claims.heartbeat(db, task_id, world["a"], store)


def test_overlapping_siblings_serialize_and_conflict_is_posted_once(world, store):
    first = _task(priority=1)
    second = _task(priority=2)
    with session_scope() as db:
        current = scope_plan.plan(db, PROJECT)
        assert current.waiting_on(second) == [first] and current.waiting_on(first) == []
        assert scope_plan.announce(db, current, PROJECT) == 1
        assert scope_plan.announce(db, current, PROJECT) == 0
        posted = db.scalar(select(Message).where(Message.task_id == second, Message.kind == "scope_conflict"))
        assert first in posted.body and posted.recipient == "all"
    with pytest.raises(ConflictError) as caught:
        with session_scope() as db:
            claims.claim(db, second, world["a"], store)
    assert first in caught.value.message
    with session_scope() as db:
        db.get(Task, first).status = "done"
    with session_scope() as db:
        assert claims.claim(db, second, world["a"], store)["status"] == "running"
        claims.release(db, second, store)


def test_cyclic_dependencies_fall_back_to_no_plan(world):
    first, second = _task(), _task()
    with session_scope() as db:
        db.get(Task, first).depends_on = [second]
        db.get(Task, second).depends_on = [first]
    with session_scope() as db:
        assert scope_plan.plan(db, PROJECT) is None

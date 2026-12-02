"""Chaos scenarios at the service layer (task 11.7): failures leave no orphaned or duplicated work.

Covered here: lease expiry of a dead runner, run cancel, credential revoked mid-run. Container-level
scenarios (kill agent container, restart Valkey, restart loom-api) live in `test_chaos_live.py`;
the 429 failover is proven by `loom-gateway/tests/test_gateway_integration.py`.

Requirements validated: BR-ACC-001.3 (requirement 41.3).
"""
from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select, text

from lib.db import SessionLocal
from lib.timeutil import utcnow
from models.coordination import Attempt
from models.project import Project, ProjectAgent
from models.run import Run
from models.work import Task
from credentials import service as credentials
from orchestrator import watchdog
from services import claims, runs

PROJECT = "chaos-proj"
ORPHAN_STATES = ("claimed", "running")


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(delete(Project).where(Project.id == PROJECT))
    session.add(Project(id=PROJECT, name="Chaos", root_path="/projects/chaos"))
    session.commit()
    yield session
    session.execute(text(
        "TRUNCATE attempts, claims, agents, project_agents, tasks, runs, run_logs, messages, agent_messages, "
        "credential_pool_members, credential_pools, credentials, projects RESTART IDENTITY CASCADE"))
    session.commit()
    session.close()


def _agent(db, agent_id: str):
    from models.agent import Agent
    row = Agent(id=agent_id, display_name=agent_id, runtime="ide_panel", max_concurrency=1, accepting_work=True,
                state="online", status="active", capabilities="[]", home_project_id=None, created_at=utcnow())
    db.add(row)
    db.add(ProjectAgent(project_id=PROJECT, agent_id=agent_id))
    db.flush()
    return row


def _task(db) -> Task:
    task = Task(id="t-" + uuid4().hex[:10], project_id=PROJECT, title="Chaos work", status="ready",
                touches=["src/x"], component="core", depends_on=[], acceptance="[]", description="d", priority=5,
                assigned_agent_id=None, assigned_agent_name="", attempts=0, max_attempts=3, result="",
                review_verdict="", review_notes="", created_by="operator", created_at=utcnow(),
                updated_at=utcnow())
    db.add(task)
    db.flush()
    return task


def _orphans(db) -> int:
    """Tasks claimed or running that have no live run behind them."""
    live = select(Run.task_id).where(Run.status.in_(ORPHAN_STATES))
    return db.scalar(select(func.count()).select_from(Task).where(
        Task.project_id == PROJECT, Task.status.in_(ORPHAN_STATES), Task.id.not_in(live))) or 0


def test_dead_runner_lease_expiry_leaves_no_orphaned_task(db) -> None:
    agent = _agent(db, "agent-chaos")
    task = _task(db)
    db.commit()
    claims.claim(db, task.id, agent.id)
    run = runs.create(db, db.get(Task, task.id), "implement", agent, "prompt")
    run.status, run.lease_until = "running", utcnow() - timedelta(seconds=30)  # the runner was killed
    db.commit()
    assert "expired_runs=1" in watchdog.sweep(db)
    db.expire_all()
    assert db.get(Run, run.id).status == "expired"
    assert _orphans(db) == 0
    assert db.get(Task, task.id).status not in ORPHAN_STATES


def test_cancel_run_settles_task_and_never_duplicates_attempts(db) -> None:
    agent = _agent(db, "agent-chaos")
    task = _task(db)
    db.commit()
    claims.claim(db, task.id, agent.id)
    run = runs.create(db, db.get(Task, task.id), "implement", agent, "prompt")
    run.status = "running"
    db.commit()
    runs.cancel(db, run.id, requeue=True)
    runs.cancel(db, run.id, requeue=True)  # a second cancel is a no-op
    db.expire_all()
    assert db.get(Task, task.id).status == "ready" and _orphans(db) == 0
    assert db.scalar(select(func.count()).select_from(Attempt).where(Attempt.task_id == task.id)) == 1


def test_revoked_credential_is_never_selected_again(db) -> None:
    pool = credentials.create_pool(db, PROJECT, "chaos-pool")
    first = credentials.create_credential(db, "openai", "sk-" + "a" * 24, {})
    second = credentials.create_credential(db, "openai", "sk-" + "b" * 24, {})
    credentials.bind(db, pool["id"], first["id"])
    credentials.bind(db, pool["id"], second["id"])
    credentials.delete_credential(db, first["id"])  # revoked mid-run
    for _ in range(5):
        chosen = credentials.select_for_pool(db, pool["id"])
        assert chosen is not None and chosen["id"] == second["id"]
    credentials.delete_credential(db, second["id"])
    assert credentials.select_for_pool(db, pool["id"]) is None  # work queues, nothing crashes


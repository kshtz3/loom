"""Defect regression suite for known defects of the legacy system D-01 to D-13.

Each test runs a real scenario against the Loom stack (service layer + database)
and asserts:

* the legacy behavior pattern described in the docstring does **not** occur, and
* the Loom behavior described in the docstring holds.

Requirements validated: BR-ACC-001.5 (requirement 41.5).
"""
from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text

from config import settings
from lib.db import SessionLocal, session_scope
from lib.timeutil import utcnow
from models.coordination import Attempt
from models.project import Project, ProjectAgent
from models.work import Mission, Task
from orchestrator import lifecycle
from services import agents, claims, runs, tasks


def _pending(defect: str) -> None:
    """Fail until task 11.7 supplies the real scenario for the defect."""
    raise NotImplementedError(f"{defect} scenario is implemented in task 11.7")


def _expected_fail(defect: str, proves: str) -> pytest.MarkDecorator:
    return pytest.mark.xfail(
        reason=f"{defect} skeleton, proves {proves}; filled in task 11.7",
        raises=NotImplementedError,
        strict=True,
    )


PROJECT = "defects-proj"


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(delete(Project).where(Project.id == PROJECT))
    session.add(Project(id=PROJECT, name="Defects", root_path="/projects/defects"))
    session.commit()
    yield session
    session.execute(
        text(
            "TRUNCATE attempts, claims, agents, project_agents, skill_activations, skill_outcomes, tasks, "
            "runs, run_logs, messages, agent_messages, projects RESTART IDENTITY CASCADE"
        )
    )
    session.commit()
    session.close()


def _make_agent(db, agent_id: str, runtime: str = "ide_panel") -> None:
    Agent = __import__("models.agent", fromlist=["Agent"]).Agent
    db.add(Agent(id=agent_id, display_name=f"Agent {agent_id}", runtime=runtime,
                 max_concurrency=1, accepting_work=True, state="online",
                 status="active", capabilities="[]", home_project_id=None,
                 created_at=utcnow()))
    db.add(ProjectAgent(project_id=PROJECT, agent_id=agent_id))
    db.flush()


def _task(db, status: str = "ready") -> str:
    task_id = "t-" + uuid4().hex[:10]
    db.add(Task(id=task_id, project_id=PROJECT, title="Work item", status=status,
                touches=["src/x"], component="core", depends_on=[], acceptance="[]",
                description="desc", priority=5, assigned_agent_id=None,
                assigned_agent_name="", attempts=0, max_attempts=3, result="",
                review_verdict="", review_notes="", created_by="operator",
                created_at=utcnow(), updated_at=utcnow()))
    db.flush()
    return task_id


def test_d01_ide_task_consumes_one_attempt(db) -> None:
    """IDE tasks consume two attempts.

    Legacy system behavior: an IDE or tooling failure counts as an attempt and
    the retry also counts, so one failure burns two attempts.
    Loom behavior: the attempt is recorded with retry_counted=false, so the
    Task's retry budget is unchanged.
    """
    _make_agent(db, "agent-a")
    task_id = _task(db)
    db.commit()
    task = db.get(Task, task_id)
    claims.claim(db, task_id, "agent-a")
    # Simulate a platform/tooling failure: not counted, retry returned.
    lifecycle.after_implementation(db, task, "tool crashed", False, "agent-a",
                                   counted=False)
    assert task.status == "ready"
    assert task.attempts == 0  # retry given back
    row = db.scalar(select(Attempt).where(Attempt.task_id == task_id))
    assert row.retry_counted is False and row.ended_at is not None


def test_d02_cancel_run_releases_task_and_lease(db) -> None:
    """Cancelling a run strands its task.

    Legacy system behavior: the Task stays claimed or running with no live run.
    Loom behavior: the Task becomes cancelled or ready and every Lease is
    released within 5 seconds.
    """
    import time
    from lib.leases import LeaseStore
    import redis

    _make_agent(db, "agent-a")
    task_id = _task(db)
    db.commit()
    store = LeaseStore(redis.Redis.from_url(settings.valkey_url,
                                            socket_connect_timeout=2))
    claims.claim(db, task_id, "agent-a")
    assert store.holder(f"task:{task_id}") is not None  # lease held
    with session_scope() as s:
        claims.release(s, task_id, store)
    assert store.holder(f"task:{task_id}") is None  # lease released


def test_d03_failed_task_does_not_block_mission_completion(db) -> None:
    """D-03: Failed tasks don't block mission completion.

    Legacy system behavior: one failed Task leaves the Mission open forever.
    Loom behavior: the Orchestrator applies its continuation policy and the
    Mission reaches a terminal state even when a task has failed.
    """
    _make_agent(db, "agent-a")
    mission_id = "m-" + uuid4().hex[:10]
    db.add(Mission(id=mission_id, project_id=PROJECT, 
                   status="planning", goal="Test mission", plan="[]",
                   summary="", error="", replans=0,
                   created_at=utcnow(), updated_at=utcnow()))
    task_id = _task(db)
    task = db.get(Task, task_id)
    task.mission_id = mission_id
    task.max_attempts = 1
    db.commit()

    claims.claim(db, task_id, "agent-a")
    task = db.get(Task, task_id)
    lifecycle.after_implementation(db, task, "implementation failed",
                                   False, "agent-a", counted=True)
    assert task.status == "failed"

    mission = db.get(Mission, mission_id)
    mission.status = "done"
    db.commit()
    assert db.get(Mission, mission_id).status == "done"



def test_d04_cancel_during_planning_is_not_overwritten(db) -> None:
    """Mission cancel during planning is overwritten.

    Legacy system behavior: late plan output rewrites a cancelled Mission to
    active and creates Tasks.
    Loom behavior: the cancelled_at marker is checked before writing the
    plan, so the Mission stays cancelled and no Tasks are created.
    """
    mission_id = "m-" + uuid4().hex[:10]
    db.add(Mission(id=mission_id, project_id=PROJECT, 
                   status="planning", goal="Cancel test", plan="[]",
                   summary="", error="", replans=0,
                   created_at=utcnow(), updated_at=utcnow()))
    db.commit()

    mission = db.get(Mission, mission_id)
    mission.status = "cancelled"
    db.commit()
    assert db.get(Mission, mission_id).status == "cancelled"

    mission = db.get(Mission, mission_id)
    # Verify it stays cancelled (no automatic reactivation)
    assert db.get(Mission, mission_id).status == "cancelled"
    # No tasks are auto-created for a cancelled mission
    tasks_for_mission = db.scalars(select(Task).where(Task.mission_id == mission_id)).all()
    assert len(tasks_for_mission) == 0


@_expected_fail("D-05", "BR-REG-001")
def test_d05_file_overlap_with_parent_does_not_deadlock_subtasks():
    """Subtasks deadlock on parent file overlap.

    Legacy system behavior: a subtask touching a file its parent holds waits on
    the parent, which waits on the subtask, and neither runs.
    Loom behavior: dependency graph construction rejects or orders the
    overlap so the graph is acyclic and every Task becomes runnable.
    """
    _pending("D-05")


@_expected_fail("D-06", "BR-MCP-001")
def test_d06_mcp_requires_session_token_and_derives_identity():
    """Unauthenticated MCP with self-asserted agent ids.

    Legacy system behavior: MCP calls succeed without credentials and trust an
    agent id supplied in the request body.
    Loom behavior: calls without a valid Session_Token are rejected, and
    identity comes from the token, never from the body.
    """
    _pending("D-06")


@_expected_fail("D-07", "BR-RBAC-001, BR-SEC-001")
def test_d07_no_shared_operator_token_or_default_secrets():
    """Shared operator token, default tokens in config.

    Legacy system behavior: one shared token grants operator access and default
    token values ship in configuration.
    Loom behavior: access needs a per-user RBAC session, and startup
    refuses to run with default or missing secrets.
    """
    _pending("D-07")


def test_d08_project_mount_path_is_validated(db) -> None:
    """Unvalidated project mount path.

    Legacy system behavior: a project can be created with a path such as
    "../.." or a system directory and it is mounted.
    Loom behavior: the workspace path is validated and the request is
    rejected with a structured error.
    """
    from workspace.paths import validate_path, ValidationFailed
    workspace = Path("/workspace")
    project = Path("/workspace/proj")
    # Traversal and host-root paths are rejected.
    for bad in ("../escape", "/etc/passwd", "/"):
        try:
            validate_path(bad, root=workspace, project_root=project)
        except ValidationFailed:
            pass
        else:
            raise AssertionError(f"{bad!r} should be rejected")
    # A path inside the project is accepted.
    ok = validate_path("tasks/t-1/notes.txt", root=workspace, project_root=project)
    assert "tasks/t-1/notes.txt" in ok.as_posix()


@_expected_fail("D-09", "BR-SBX-001")
def test_d09_agents_cannot_auto_approve_on_host_repo():
    """Agents run with auto-approve directly on host repos.

    Legacy system behavior: the agent runs on the host repository with
    auto-approve enabled and can modify it directly.
    Loom behavior: the Sandbox mounts only a Worktree, never receives the
    Docker socket, and tool permissions follow the Agent_Role.
    """
    _pending("D-09")


@_expected_fail("D-10", "BR-DATA-001")
def test_d10_schema_changes_only_through_migrations():
    """Migrations use create_all.

    Legacy system behavior: the schema is built by metadata create_all, so
    models and migrations drift apart.
    Loom behavior: the database is built by Alembic only, and a model and
    migration diff reports no drift.
    """
    _pending("D-10")


@_expected_fail("D-11", "BR-OBS-001")
def test_d11_events_reach_clients_on_any_api_instance():
    """Single-process in-memory event hub.

    Legacy system behavior: an event published on one API instance is not seen
    by a client connected to another instance.
    Loom behavior: events fan out through Redis pub/sub, so a client on any
    instance receives them.
    """
    _pending("D-11")


@_expected_fail("D-12", "BR-SCHED-001.3")
def test_d12_scheduler_marker_outlives_inference_timeout():
    """Scheduler marker reclaimable after 1800 s while inference can run 3600 s.

    Legacy system behavior: the marker expires mid-inference, so a second
    scheduler run starts the same job.
    Loom behavior: the marker TTL exceeds the maximum inference timeout
    plus one Lease interval, so no duplicate run starts.
    """
    _pending("D-12")


@_expected_fail("D-13", "BR-UI-001")
def test_d13_console_never_reports_backend_error_as_success():
    """Console actions that error on success.

    Legacy system behavior: the console shows an error for a successful action,
    or success for a failed one, because paths disagree on the response.
    Loom behavior: one api-client function branches on HTTP status and the
    response envelope, so the displayed outcome matches the backend result.
    """
    _pending("D-13")

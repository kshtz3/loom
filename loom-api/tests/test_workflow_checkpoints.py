"""Durable workflow checkpoints: idempotent steps, resume, cancel-wins, approval pauses and retry backoff.

**Validates: Requirements 10.1, 10.2, 10.3, 10.4, 10.5, 10.6**
"""
from datetime import timedelta

import pytest
from hypothesis import given, strategies as st
from sqlalchemy import delete, select

from approvals import service as approvals
from lib.db import session_scope
from lib.timeutil import utcnow
from models.coordination import WorkflowCheckpoint
from models.project import Project
from models.work import Mission, Task
from orchestrator import dispatcher, lifecycle, llm, missions, plan_flow
from registry import service as registry
from scheduler import engine
from services import tasks as task_service
from workflow import checkpoints, retry

PROJECT = "wf-alpha"
PLAN = {"summary": "s", "tasks": [{"title": "Do the thing", "component": "root", "touches": ["a.py"],
                                    "description": "d", "acceptance": ["it works"]}]}
RESULT = llm.LLMResult(content="{}", latency_ms=1, model="m")


def _wipe(session) -> None:
    session.execute(delete(Project).where(Project.id == PROJECT))
    session.execute(delete(WorkflowCheckpoint).where(WorkflowCheckpoint.workflow_key.like("wf-%")))


@pytest.fixture
def db():
    with session_scope() as session:
        _wipe(session)
        session.add(Project(id=PROJECT, name="WF", root_path="/projects/wf", status="active"))
    with session_scope() as session:
        yield session
    with session_scope() as session:
        _wipe(session)


def _mission(db, status: str = "planning", mission_id: str = "wf-m1") -> Mission:
    row = Mission(id=mission_id, project_id=PROJECT, goal="Plan something useful", status=status)
    db.add(row)
    db.flush()
    return row


def _task(db, status: str = "ready", task_id: str = "wf-t1") -> Task:
    row = Task(id=task_id, project_id=PROJECT, title="Work", status=status, acceptance=[])
    db.add(row)
    db.flush()
    return row


def _count_tasks(db, mission_id: str) -> int:
    return len(list(db.scalars(select(Task).where(Task.mission_id == mission_id))))


def test_replayed_step_returns_stored_result_and_runs_nothing(db) -> None:
    calls: list[int] = []

    def action() -> dict:
        calls.append(1)
        return {"made": 3}

    first = checkpoints.run_step(db, checkpoints.MISSION, "wf-a", "step-1", action)
    again = checkpoints.run_step(db, checkpoints.MISSION, "wf-a", "step-1", action)
    assert first == again == {"made": 3} and len(calls) == 1
    assert checkpoints.completed_steps(db, checkpoints.MISSION, "wf-a") == {"step-1"}
    assert checkpoints.once(db, checkpoints.MISSION, "wf-a", "p", "step-1")[1] is False


def test_resume_point_reports_last_phase_and_finished_flag(db) -> None:
    checkpoints.record(db, checkpoints.MISSION, "wf-b", "planned", {"n": 1})
    point = checkpoints.resume_point(db, checkpoints.MISSION, "wf-b")
    assert point["phase"] == "planned" and point["state"] == {"n": 1} and point["finished"] is False
    checkpoints.cancel(db, checkpoints.MISSION, "wf-b", "tester")
    assert checkpoints.resume_point(db, checkpoints.MISSION, "wf-b")["finished"] is True
    assert checkpoints.resume_point(db, checkpoints.MISSION, "wf-none")["phase"] is None


def test_task_transition_writes_a_checkpoint_in_the_same_transaction(db) -> None:
    task = _task(db)
    registry.transition(db, task, "claimed", "tester")
    last = checkpoints.latest(db, checkpoints.TASK, task.id)
    assert last.phase == "claimed" and last.state_json["from"] == "ready"
    db.rollback()
    assert checkpoints.latest(db, checkpoints.TASK, "wf-t1") is None


def test_cancel_during_planning_wins_over_the_late_plan(db) -> None:
    mission = _mission(db)
    assert plan_flow.begin(db, 900) is not None
    db.commit()
    missions.cancel(db, mission.id, "tester")
    assert plan_flow.apply_result(db, mission.id, "plan", PLAN, RESULT, []) is None
    db.commit()
    db.expire_all()
    assert db.get(Mission, mission.id).status == "cancelled" and _count_tasks(db, mission.id) == 0
    assert checkpoints.is_cancelled(db, checkpoints.MISSION, mission.id)


def test_late_failure_does_not_overwrite_a_cancelled_mission(db) -> None:
    mission = _mission(db, status="cancelled")
    assert plan_flow.fail(db, mission.id, "plan", "m", "boom") is False
    assert mission.status == "cancelled"


def test_plan_is_applied_once_and_replay_creates_no_second_task_set(db) -> None:
    mission = _mission(db)
    assert plan_flow.apply_result(db, mission.id, "plan", PLAN, RESULT, []) == 1
    assert mission.status == "running"
    mission.status = "planning"
    assert plan_flow.apply_result(db, mission.id, "plan", PLAN, RESULT, []) == 1
    assert _count_tasks(db, mission.id) == 1


def test_inflight_marker_blocks_duplicate_planning_and_a_restart_resumes(db) -> None:
    mission = _mission(db)
    picked = plan_flow.begin(db, 900)
    assert picked is not None and picked[0].id == mission.id and picked[1] == "plan"
    assert plan_flow.begin(db, 900) is None
    row = checkpoints.get_step(db, checkpoints.MISSION, mission.id, "plan:0:started")
    row.state_json = {**row.state_json, "owner": "proc_dead"}
    assert plan_flow.begin(db, 900) is not None
    plan_flow.release(db, mission.id, "plan")
    assert plan_flow.begin(db, 900) is not None


def test_cancelled_mission_is_never_picked_for_planning(db) -> None:
    mission = _mission(db)
    checkpoints.cancel(db, checkpoints.MISSION, mission.id, "tester")
    assert plan_flow.begin(db, 900) is None


def test_stale_job_marker_outlives_a_long_inference() -> None:
    assert engine.stale_after_seconds(60) == engine.STALE_RUN_SECONDS
    assert engine.stale_after_seconds(3600) == 3900


def test_approval_pauses_the_task_workflow_and_a_grant_resumes_it(db) -> None:
    task = _task(db, "running")
    row = approvals.request(db, project_id=PROJECT, operation="delete_persistent_data", requested_by="a",
                            target="thing:1", task_id=task.id)
    assert checkpoints.paused_on(db, checkpoints.TASK, task.id) == [row.id]
    approvals.decide(db, row.id, "grant", "boss", "ok")
    assert checkpoints.paused_on(db, checkpoints.TASK, task.id) == []
    assert checkpoints.latest(db, checkpoints.TASK, task.id).phase == checkpoints.RESUMED


def test_denied_approval_aborts_the_pause(db) -> None:
    task = _task(db, "running", "wf-t2")
    row = approvals.request(db, project_id=PROJECT, operation="delete_persistent_data", requested_by="a",
                            target="thing:2", task_id=task.id)
    approvals.decide(db, row.id, "deny", "boss", "no")
    assert checkpoints.latest(db, checkpoints.TASK, task.id).phase == checkpoints.ABORTED
    assert checkpoints.settle_pause(db, checkpoints.TASK, task.id, row.id, "denied") == checkpoints.ABORTED


def test_counted_failure_sets_backoff_and_dispatch_waits_for_it(db) -> None:
    task = _task(db, "running")
    task.attempts, task.max_attempts = 1, 3
    lifecycle.failed_attempt(db, task, "boom", "tester")
    assert task.status == "ready" and task.not_before is not None
    wait = (task.not_before - utcnow()).total_seconds()
    assert 0 < wait <= retry.DEFAULT_BACKOFF_SECONDS
    project = db.get(Project, PROJECT)
    db.flush()
    assert dispatcher._candidates(db, project) == []
    task.not_before = utcnow() - timedelta(seconds=1)
    db.flush()
    assert dispatcher._candidates(db, project) == [task]


def test_uncounted_failure_has_no_backoff(db) -> None:
    task = _task(db, "running")
    task.attempts, task.max_attempts = 1, 3
    lifecycle.failed_attempt(db, task, "platform", "tester", counted=False)
    assert task.status == "ready" and task.not_before is None


def test_project_override_sets_the_task_attempt_limit(db) -> None:
    from lib.schemas import TaskIn

    default = task_service.create(db, TaskIn(project_id=PROJECT, title="Default limit"), commit=False)
    assert default.max_attempts == 3
    db.get(Project, PROJECT).max_task_attempts = 5
    custom = task_service.create(db, TaskIn(project_id=PROJECT, title="Custom limit"), commit=False)
    assert custom.max_attempts == 5


def test_backoff_examples_and_attempt_limit() -> None:
    assert [retry.backoff_seconds(n, 30) for n in (0, 1, 2, 3)] == [0, 30, 60, 120]
    assert retry.backoff_seconds(40, 30) == retry.MAX_BACKOFF_SECONDS
    assert retry.attempt_limit(None, 3) == 3 and retry.attempt_limit(5, 3) == 5 and retry.attempt_limit(0, 0) == 1
    now = utcnow()
    assert retry.not_before(now, 0) is None and retry.not_before(now, 2, 10) == now + timedelta(seconds=20)
    assert retry.is_due(None, now) and not retry.is_due(now + timedelta(seconds=1), now)


@given(st.integers(min_value=1, max_value=60), st.integers(min_value=0, max_value=600))
def test_backoff_never_decreases_and_never_exceeds_the_cap(attempts: int, base: int) -> None:
    now, later = retry.backoff_seconds(attempts, base), retry.backoff_seconds(attempts + 1, base)
    assert 0 <= now <= later <= retry.MAX_BACKOFF_SECONDS

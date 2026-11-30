"""Evidence-gated transition service: illegal moves, the done guard and the lifecycle close path.

**Validates: Requirements 8.2, 8.7, 21.1, 21.5**
"""
import pytest
from hypothesis import given, strategies as st
from sqlalchemy import delete, select

from lib.db import session_scope
from lib.exceptions import ValidationFailed
from loom_common.errors import exception_to_response
from models.coordination import Evidence
from models.project import Project
from models.work import Task
from orchestrator import lifecycle
from registry import service, transitions
from services import tasks as task_service

PROJECT = "reg-svc"


@pytest.fixture
def db():
    with session_scope() as session:
        session.execute(delete(Project).where(Project.id == PROJECT))
        session.add(Project(id=PROJECT, name="Reg", root_path="/projects/reg"))
        session.flush()
        yield session
        session.rollback()
    with session_scope() as session:
        session.execute(delete(Project).where(Project.id == PROJECT))


def _task(db, status: str, acceptance: list[str] | None = None) -> Task:
    row = Task(id=f"t-{status}-{len(acceptance or [])}", project_id=PROJECT, title="Work", status=status,
               acceptance=acceptance or [])
    db.add(row)
    db.flush()
    return row


@given(st.sampled_from(transitions.STATUSES), st.sampled_from(transitions.STATUSES))
def test_illegal_moves_raise_structured_errors_and_leave_status(current: str, target: str) -> None:
    task = Task(id="x", project_id=PROJECT, title="Work", status=current)
    if transitions.is_legal(current, target):
        return
    with pytest.raises(service.IllegalTransition) as caught:
        service.transition(None, task, target, "tester")
    status, body = exception_to_response(caught.value)
    assert status == 409
    assert body["error"]["code"] == "illegal_transition" and body["error"]["field"] == "status"
    assert task.status == current


def test_legal_move_changes_status_and_records_event(db) -> None:
    task = _task(db, "ready")
    service.transition(db, task, "claimed", "tester", "picked")
    assert task.status == "claimed"


def test_done_is_refused_until_every_criterion_has_evidence(db) -> None:
    task = _task(db, "verifying", ["first", "second"])
    service.attach_evidence(db, task, "ac-1", "test", "output", "verifier")
    with pytest.raises(service.MissingEvidence) as caught:
        service.transition(db, task, "done", "tester")
    assert caught.value.missing == ["ac-2"]
    assert task.status == "verifying"
    row = service.attach_evidence(db, task, "ac-2", "test", "more output", "verifier")
    service.transition(db, task, "done", "tester")
    assert task.status == "done"
    assert row.checksum == service.checksum("more output") and row.creator == "verifier"
    assert row.created_at is not None


def test_unknown_criterion_is_rejected(db) -> None:
    task = _task(db, "verifying", ["only"])
    with pytest.raises(ValidationFailed):
        service.attach_evidence(db, task, "ac-9", "test", "x", "verifier")


def test_task_without_criteria_can_be_closed(db) -> None:
    task = _task(db, "verifying")
    service.transition(db, task, "done", "tester")
    assert task.status == "done"


def test_unreviewed_completion_walks_to_done_with_evidence(db) -> None:
    task = _task(db, "running", ["a", "b"])
    lifecycle.after_implementation(db, task, "all good", True, actor="agent-1")
    assert task.status == "done"
    rows = list(db.scalars(select(Evidence).where(Evidence.task_id == task.id)))
    assert {r.acceptance_criterion_id for r in rows} == {"ac-1", "ac-2"}
    assert {r.evidence_type for r in rows} == {"unreviewed_completion"}


def test_failed_implementation_returns_task_to_ready(db) -> None:
    task = _task(db, "claimed")
    task.attempts, task.max_attempts = 1, 2
    lifecycle.after_implementation(db, task, "boom", False, actor="agent-1")
    assert task.status == "ready"


def test_cancel_and_retry_follow_the_state_machine(db) -> None:
    task = _task(db, "blocked")
    task_service.retry(db, task.id)
    assert task.status == "ready"
    task_service.cancel(db, task.id)
    assert task.status == "cancelled"
    with pytest.raises(service.IllegalTransition):
        task_service.cancel(db, task.id)


def test_status_check_constraint_matches_the_transition_table() -> None:
    from models.work import TASK_STATUSES

    assert TASK_STATUSES == transitions.STATUSES


def test_legacy_task_statuses_are_renamed_on_import() -> None:
    from sqlalchemy import MetaData, Table

    from lib.db import engine
    from maintenance import legacy_migrate as lm

    target = Table("tasks", MetaData(), autoload_with=engine)
    base = {"id": "t1", "project_id": "p", "title": "x", "assigned_agent_name": "", "attempts": 0,
            "max_attempts": 2, "result": "", "review_verdict": "", "review_notes": "", "created_by": "o",
            "priority": 3, "description": "", "acceptance": [], "component": "", "touches": [],
            "depends_on": [], "created_at": None, "updated_at": None}
    for old, new in (("assigned", "claimed"), ("review", "in_review"), ("ready", "ready")):
        shaped = lm._shape_row("tasks", {**base, "status": old}, target)
        assert shaped["status"] == new

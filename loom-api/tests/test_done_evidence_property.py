"""Property 2 (task 5.3): Done tasks always carry complete evidence.

Random sequences of status moves and evidence attachments run against the evidence-gated transition
service. After every step, a Task in `done` must have Evidence for each of its acceptance criteria.
"""
import uuid

import pytest
from hypothesis import HealthCheck, event, given, settings, strategies as st
from sqlalchemy import delete

from lib.db import session_scope
from lib.exceptions import ConflictError, ValidationFailed
from models.project import Project
from models.work import Task
from registry import service, transitions

PROJECT = "done-evidence-prop"

_ATTACH = st.tuples(st.just("attach"), st.integers(min_value=1, max_value=5))
_MOVE = st.tuples(st.just("move"), st.integers(min_value=0, max_value=20))
_ADVANCE = st.tuples(st.just("advance"), st.just(0))
_STEPS = st.lists(st.one_of(_ATTACH, _MOVE, _ADVANCE, _ADVANCE, _ADVANCE), max_size=40)
HAPPY_PATH = ("backlog", "ready", "claimed", "running", "in_review", "verifying", "done")


@pytest.fixture(scope="module")
def db():
    with session_scope() as session:
        session.execute(delete(Project).where(Project.id == PROJECT))
        session.add(Project(id=PROJECT, name="Done evidence", root_path="/projects/done-evidence"))
        session.flush()
        yield session
        session.rollback()
    with session_scope() as session:
        session.execute(delete(Project).where(Project.id == PROJECT))


# Feature: loom-platform, Property 2: Done tasks always carry complete evidence
@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(criteria=st.integers(min_value=0, max_value=4), steps=_STEPS)
def test_property_2_done_tasks_carry_evidence_for_every_criterion(
    db, criteria: int, steps: list[tuple[str, int]],
) -> None:
    """Feature: loom-platform, Property 2: Done tasks always carry complete evidence."""
    task = Task(id=f"t-{uuid.uuid4().hex[:12]}", project_id=PROJECT, title="Work",
                status=transitions.INITIAL_STATUS, acceptance=[f"criterion {i}" for i in range(criteria)])
    db.add(task)
    db.flush()
    for kind, value in steps:
        try:
            if kind == "attach":
                service.attach_evidence(db, task, f"ac-{value}", "test", f"output {value}", "verifier")
            elif kind == "advance":
                if task.status in HAPPY_PATH[:-1]:
                    service.transition(db, task, HAPPY_PATH[HAPPY_PATH.index(task.status) + 1], "tester")
            else:
                targets = transitions.allowed_targets(task.status)
                if targets:
                    service.transition(db, task, targets[value % len(targets)], "tester")
        except (ConflictError, ValidationFailed):
            pass
        if task.status == "done":
            event("reached done")
            assert service.missing_criteria(db, task) == []

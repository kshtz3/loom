"""Tests for Task 10.6a/10.6b: real loop handlers, agent_learning injection, and scheduler loop_runner."""
from sqlalchemy import select, text

from lib.db import SessionLocal
from models.project import Project
from models.skill import AgentLearning
from models.work import Mission, Task
from orchestrator import llm_fallback, loop_engine, sandbox_dispatch
from scheduler import jobs
from services import quality_findings
from skills import learning

PROJ = "loop-wire-proj"
TABLES = "agent_learning, workflow_checkpoints, events, tasks, missions, projects"


def _reset(db) -> None:
    db.rollback()
    db.expunge_all()
    db.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    db.add(Project(id=PROJ, name="Loop Wire", root_path="/projects/loop-wire", status="active"))
    db.commit()


def test_default_handlers_plan_verify_evaluate_and_record_learning() -> None:
    db = SessionLocal()
    try:
        _reset(db)
        loop_engine.start_loop(
            db, PROJ, goal="Build feature Z", mode="autonomous_within_policy", loop_id="lp-wire"
        )
        # Advance understand -> research -> requirements -> plan
        for _ in range(4):
            state = loop_engine.step(db, PROJ, loop_id="lp-wire")
        assert state["mission_id"] is not None
        mission = db.get(Mission, state["mission_id"])
        assert mission is not None
        assert mission.goal == "Build feature Z"

        # Add a failed task and severe quality finding -> verify must fail
        db.add(Task(id="t-wire-1", project_id=PROJ, mission_id=mission.id, title="Broken", component="api", status="failed"))
        db.commit()
        quality_findings.record(
            db, PROJ, "lint", [{"file": "a.py", "line": 1, "severity": "critical", "rule": "E1", "message": "err"}], "qa"
        )
        state = loop_engine.step(db, PROJ, loop_id="lp-wire")  # execute
        state = loop_engine.step(db, PROJ, loop_id="lp-wire")  # verify
        assert state["last_verify_passed"] is False

        # Advance repair -> integrate -> evaluate
        loop_engine.step(db, PROJ, loop_id="lp-wire")
        loop_engine.step(db, PROJ, loop_id="lp-wire")
        state = loop_engine.step(db, PROJ, loop_id="lp-wire")
        assert state["remaining_requirements"] >= 1
        lessons = list(db.scalars(select(AgentLearning).where(AgentLearning.role_tag == "orchestrator")))
        assert len(lessons) == 1
        assert lessons[0].outcome_passed is False
    finally:
        _reset(db)
        db.close()


def test_sandbox_compile_injects_role_learning_brief() -> None:
    db = SessionLocal()
    try:
        _reset(db)
        learning.record_lesson(
            db,
            role_tag="backend_engineer",
            attempt_id="att-prev-1",
            outcome_passed=False,
            failure_category="migration",
            lesson_learned="Always verify alembic heads == 1 before merging.",
        )
        project = db.get(Project, PROJ)
        task = Task(id="t-compile-1", project_id=PROJ, title="Add endpoint", component="api")
        role, compiled, _, _ = sandbox_dispatch._compile_task_launch(db, project, task)
        assert role == "backend_engineer"
        assert "Always verify alembic heads == 1 before merging." in compiled.tiers["tier_5_untrusted"]
    finally:
        _reset(db)
        db.close()


def test_scheduler_run_loop_runner_advances_running_loop() -> None:
    db = SessionLocal()
    try:
        _reset(db)
        loop_engine.start_loop(db, PROJ, goal="Auto tick", mode="autonomous_within_policy", loop_id="lp-sched")
        result = jobs.run_loop_runner()
        assert "loops_advanced=1" in result
        status = loop_engine.get_status(db, PROJ, loop_id="lp-sched")
        assert status["phase"] == "research"
    finally:
        _reset(db)
        db.close()


def test_failed_mission_does_not_complete_loop_and_schema_prompt_is_preserved() -> None:
    stripped = llm_fallback._strip_json_fences("<think>reasoning</think>\n```json\n{\"ok\": true}\n```")
    assert stripped == '{"ok": true}'
    instr = llm_fallback._schema_instruction({"type": "object", "required": ["title"]})
    assert '"title"' in instr

    db = SessionLocal()
    try:
        _reset(db)
        mission = Mission(id="m-fail-1", project_id=PROJ, goal="Fail cleanly", status="failed")
        db.add(mission)
        db.commit()
        res = loop_engine._default_phase_handler("evaluate")(
            db, db.get(Project, PROJ), {"loop_id": "lp-fail", "mission_id": "m-fail-1", "iteration": 0}
        )
        assert res.success is False
        assert res.remaining_requirements == 1
    finally:
        _reset(db)
        db.close()

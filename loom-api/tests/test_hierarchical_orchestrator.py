"""Tests for Task 8.12: PlanVersion recording, D-04 late-plan discard, and D-03 monitor."""
from types import SimpleNamespace
import pytest
from sqlalchemy import select, text

from lib.db import SessionLocal
from models.project import Project
from models.work import Mission, PlanVersion, Task
from orchestrator import llm, missions, planner

PROJ = "orch-proj"
TABLES = "plan_versions, decisions, events, tasks, missions, projects"


@pytest.fixture
def db():
    s = SessionLocal()
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.add(Project(id=PROJ, name="Orch", root_path="/projects/orch"))
    s.commit()
    yield s
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.commit()
    s.close()


def test_apply_plan_records_plan_version_and_discards_when_cancelled(db) -> None:
    m = Mission(id="mis-pv", project_id=PROJ, goal="Implement auth", status="planning")
    db.add(m)
    db.commit()

    res = SimpleNamespace(model="qwen2.5:7b", latency_ms=50)
    data = {
        "summary": "Initial plan",
        "tasks": [
            {
                "title": "Add auth route",
                "component": "root",
                "touches": ["src/auth.py"],
                "description": "Implement auth",
                "acceptance": ["Tests pass"],
            }
        ],
    }
    count = planner.apply_plan(db, m, data, res, ["root"], "plan")
    db.commit()
    assert count == 1
    pv = db.scalar(select(PlanVersion).where(PlanVersion.mission_id == m.id))
    assert pv is not None
    assert pv.model == "qwen2.5:7b"
    assert pv.version == 1
    assert "accepted=1" in pv.inputs_summary

    # D-04: cancel during planning discards late plan output
    m.status = "cancelled"
    db.commit()
    late_count = planner.apply_plan(db, m, data, res, ["root"], "replan")
    db.commit()
    assert late_count == 0


def test_monitor_closes_mission_with_failures_when_replans_exhausted(db) -> None:
    m = Mission(id="mis-d03", project_id=PROJ, goal="Goal", status="running", replans=99)
    db.add(m)
    db.add(Task(id="tk-done", project_id=PROJ, mission_id=m.id, title="Done", status="done"))
    db.add(Task(id="tk-fail", project_id=PROJ, mission_id=m.id, title="Fail", status="failed"))
    db.commit()

    missions.monitor(db)
    assert db.get(Mission, m.id).status == "completed_partial"

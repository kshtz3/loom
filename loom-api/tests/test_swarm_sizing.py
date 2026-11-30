"""Tests for Task 8.11: dynamic swarm sizing and PlanVersion rationale recording."""
import pytest
from sqlalchemy import select, text

from lib.db import SessionLocal
from models.project import Project
from models.work import Mission, PlanVersion, Task
from swarm.sizing import SwarmSizingInputs, compute_swarm_plan, plan_and_record_swarm

PROJ = "swarm-sizing-proj"
TABLES = "plan_versions, tasks, missions, projects"


@pytest.fixture
def db():
    s = SessionLocal()
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.add(Project(id=PROJ, name="Sizing", root_path="/projects/sizing"))
    s.commit()
    yield s
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.commit()
    s.close()


def test_compute_swarm_plan_respects_tightest_cap() -> None:
    plan = compute_swarm_plan(
        SwarmSizingInputs(
            complexity="high",
            affected_modules=5,
            total_tasks=6,
            ready_parallel_tasks=5,
            credential_headroom=3,
            container_capacity=6,
            budget_remaining_usd=10.0,
            current_agents=1,
        )
    )
    assert plan.target_agents == 3
    assert plan.action == "grow"
    assert plan.delta == 2
    assert plan.limiting_factor == "credential_headroom"
    assert "credential_headroom" in plan.rationale


def test_compute_swarm_plan_shrinks_when_no_ready_work() -> None:
    plan = compute_swarm_plan(
        SwarmSizingInputs(
            total_tasks=2,
            ready_parallel_tasks=0,
            current_agents=3,
        )
    )
    assert plan.target_agents == 0
    assert plan.action == "shrink"
    assert plan.delta == -3


def test_plan_and_record_swarm_grows_and_shrinks_with_task_graph(db) -> None:
    m = Mission(id="mis-size", project_id=PROJ, goal="Build feature", budget_limit_usd=5.0)
    db.add(m)
    db.add(Task(id="tk-1", project_id=PROJ, mission_id=m.id, title="A", status="ready", component="api"))
    db.add(Task(id="tk-2", project_id=PROJ, mission_id=m.id, title="B", status="ready", component="ui"))
    db.commit()

    p1 = plan_and_record_swarm(db, mission_id=m.id, container_capacity=4, credential_headroom=4)
    assert p1.target_agents == 2
    assert p1.action == "grow"

    pv = db.scalar(select(PlanVersion).where(PlanVersion.mission_id == m.id))
    assert pv is not None
    assert "target=2" in pv.rationale
    assert pv.plan_json["swarm_plan"]["target_agents"] == 2
    roles = {r["role"] for r in pv.plan_json["role_allocations"]}
    assert roles == {"backend-engineer", "frontend-engineer"}

    # Complete both tasks -> swarm plan shrinks to 0
    for tid in ("tk-1", "tk-2"):
        db.get(Task, tid).status = "done"
    db.commit()

    p2 = plan_and_record_swarm(db, mission_id=m.id, container_capacity=4, credential_headroom=4)
    assert p2.target_agents == 0

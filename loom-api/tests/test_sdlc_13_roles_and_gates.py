"""Tests for Task 8.33: 13-role 7-department SDLC matrix, 5-tier compiler wiring, and 4-gate verifier."""
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from lib.db import SessionLocal
from lib.exceptions import ValidationFailed
from models.coordination import Evidence
from models.project import Project
from models.work import Mission, PlanVersion, Task
from orchestrator import compiler, planner, policy
from orchestrator.compiler import PermissionAttenuationError, PermissionSet
from orchestrator.quality_gates import (
    FOUR_GATE_ORDER,
    MAX_TRAJECTORY_STEPS,
    FourGateVerifier,
    GateOutcome,
    enforce_trajectory_cap,
    evaluate_retry_escalation,
)
from registry import roles
from registry.specialist_roles import (
    SDLC_13_ROLES,
    SDLC_DEPARTMENTS,
    SPECIALIST_ROLES,
    get_sdlc_role,
    roles_for_department,
)

PROJ = "sdlc-proj"
TABLES = "evidence, plan_versions, decisions, events, tasks, missions, projects"

EXPECTED_13_ROLES = (
    "global_orchestrator",
    "project_orchestrator",
    "systems_architect",
    "explorer_researcher",
    "db_migration_owner",
    "backend_engineer",
    "frontend_engineer",
    "devops_sre",
    "qa_engineer",
    "appsec_reviewer",
    "critic_challenger",
    "integrity_auditor",
    "git_integrator",
)


@pytest.fixture
def db():
    s = SessionLocal()
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.add(
        Project(
            id=PROJ,
            name="SDLCProj",
            root_path="/projects/sdlc",
            quality_rules=[
                "No em-dashes.",
                "Amethyst #24103D Golden Ratio Loom Console branding",
                "Use parameterized SQL only.",
            ],
        )
    )
    s.commit()
    yield s
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.commit()
    s.close()


def test_13_role_7_department_sdlc_matrix_and_legacy_specialist_compat() -> None:
    assert len(SDLC_DEPARTMENTS) == 7
    assert len(SDLC_13_ROLES) == 13
    assert len(SPECIALIST_ROLES) == 23
    assert tuple(spec["name"] for spec in SDLC_13_ROLES) == EXPECTED_13_ROLES

    dept_ids = {d["id"] for d in SDLC_DEPARTMENTS}
    for spec in SDLC_13_ROLES:
        assert spec["department"] in dept_ids
        assert spec["write_scope"]
        assert spec["model_tier"]
        assert len(spec["mandatory_rulebooks"]) >= 2
        validated = roles.validate_role_spec(spec)
        assert validated["name"] == spec["name"]

    for dept_id in dept_ids:
        assert len(roles_for_department(dept_id)) >= 1

    assert get_sdlc_role("explorer_researcher")["read_only"] is True
    assert get_sdlc_role("db_migration_owner")["exclusive_lock"] is True
    assert get_sdlc_role("critic_challenger")["cross_family_required"] is True


def test_planner_wires_5_tier_compiler_excludes_branding_and_persists_policy_hash(db) -> None:
    proj = db.get(Project, PROJ)
    msgs = planner.build_messages(proj, "Add health route", {"summary": "repo ctx", "components": ["loom-api"]}, 4)
    assert msgs[0]["content"] == policy.POLICY
    assert "policy_hash:" in msgs[1]["content"]
    assert "<untrusted_context>" in msgs[1]["content"]
    assert "Use parameterized SQL only." in msgs[1]["content"]
    assert "Amethyst" not in msgs[1]["content"]
    assert "#24103D" not in msgs[1]["content"]
    assert "Golden Ratio" not in msgs[1]["content"]

    mission = Mission(id="mis-833", project_id=PROJ, goal="Build API & DB", status="planning")
    db.add(mission)
    db.commit()

    llm_res = SimpleNamespace(model="qwen2.5:7b", latency_ms=25)
    plan_data = {
        "summary": "Split DB and API",
        "tasks": [
            {
                "title": "Add table migration",
                "component": "db",
                "touches": ["db/migrations"],
                "description": "Create migration",
                "acceptance": ["Alembic head is linear"],
            },
            {
                "title": "Add API endpoint",
                "component": "api",
                "touches": ["api/routes.py"],
                "description": "Create route",
                "acceptance": ["Pytest passes"],
                "depends_on": [0],
            },
        ],
    }
    created = planner.apply_plan(db, mission, plan_data, llm_res, ["db", "api"], "plan")
    db.commit()
    assert created == 2

    pv = db.scalar(select(PlanVersion).where(PlanVersion.mission_id == mission.id))
    assert pv is not None
    assignments = pv.plan_json["assignments"]
    assert len(assignments) == 2
    assert assignments[0]["role"] == "db_migration_owner"
    assert assignments[1]["role"] == "backend_engineer"
    for item in assignments:
        assert len(item["policy_hash"]) == 64
        assert len(item["tiers"]) == 5

    # Downward attenuation rejects privilege escalation
    task = db.get(Task, assignments[1]["task_id"])
    parent_perms = compiler.permissions_for_sdlc_role("explorer_researcher")
    with pytest.raises(PermissionAttenuationError):
        planner.compile_task_assignment(
            proj,
            task,
            role="backend_engineer",
            parent_permissions=parent_perms,
        )
    assert isinstance(parent_perms, PermissionSet)


def test_trajectory_cap_and_single_retry_escalation() -> None:
    ok_check = enforce_trajectory_cap(MAX_TRAJECTORY_STEPS, raise_on_exceed=False)
    assert ok_check.allowed is True
    assert ok_check.should_decompose is False

    over_check = enforce_trajectory_cap(MAX_TRAJECTORY_STEPS + 1, raise_on_exceed=False)
    assert over_check.allowed is False
    assert over_check.should_decompose is True

    with pytest.raises(ValidationFailed):
        enforce_trajectory_cap(MAX_TRAJECTORY_STEPS + 1, raise_on_exceed=True)

    sem_0 = evaluate_retry_escalation(failure_kind="semantic", retries_used=0)
    assert sem_0.retry_allowed is True and sem_0.escalate is False
    sem_1 = evaluate_retry_escalation(failure_kind="semantic", retries_used=1)
    assert sem_1.retry_allowed is False and sem_1.escalate is True

    det_1 = evaluate_retry_escalation(failure_kind="deterministic", retries_used=1)
    assert det_1.retry_allowed is True and det_1.escalate is False
    det_2 = evaluate_retry_escalation(failure_kind="deterministic", retries_used=2)
    assert det_2.retry_allowed is False and det_2.escalate is True


def test_four_gate_verifier_anti_mocking_and_ordering(db) -> None:
    verifier = FourGateVerifier()
    task_ok = Task(id="tk-4g-ok", project_id=PROJ, title="Verify clean feature", status="verifying")
    task_mock = Task(id="tk-4g-mock", project_id=PROJ, title="Catch mocked test", status="verifying")
    db.add_all([task_ok, task_mock])
    db.commit()

    # Missing gate raises ValidationFailed
    with pytest.raises(ValidationFailed):
        verifier.verify(
            db,
            task_id=task_ok.id,
            gates={"critic": lambda _t: GateOutcome(stage="critic", passed=True, summary="ok")},
            deterministic=True,
        )

    # Exceeding 20-step trajectory raises ValidationFailed
    with pytest.raises(ValidationFailed):
        verifier.verify(
            db,
            task_id=task_ok.id,
            gates={g: (lambda _t, st=g: GateOutcome(stage=st, passed=True, summary="ok")) for g in FOUR_GATE_ORDER},
            deterministic=True,
            step_count=25,
        )

    # Mocked evidence in Auditor gate fails anti-mocking check and creates repair task
    seen: list[str] = []

    def _gate(name: str, details: dict | None = None):
        def _run(_t: Task) -> GateOutcome:
            seen.append(name)
            return GateOutcome(stage=name, passed=True, summary=f"{name} ran", details=details)
        return _run

    mocked_res = verifier.verify(
        db,
        task_id=task_mock.id,
        gates={
            "critic": _gate("critic"),
            "challenger": _gate("challenger"),
            "auditor": _gate("auditor", {"mocked": True, "stdout_verified": False}),
            "success_auditor": _gate("success_auditor"),
        },
        implementer_model="qwen2.5:7b",
        verifier_model="claude-3-7-sonnet",
        step_count=12,
    )
    assert mocked_res.passed is False
    assert mocked_res.failed_stage == "auditor"
    assert mocked_res.repair_task_id is not None
    assert seen == ["critic", "challenger", "auditor"]

    # Clean 4-gate pass records 4 Evidence rows
    pass_res = verifier.verify(
        db,
        task_id=task_ok.id,
        gates={
            g: (lambda _t, st=g: GateOutcome(stage=st, passed=True, summary="verified", details={"command_exit_code": 0, "stdout_verified": True}))
            for g in FOUR_GATE_ORDER
        },
        implementer_model="qwen2.5:7b",
        verifier_model="claude-3-7-sonnet",
        step_count=18,
    )
    assert pass_res.passed is True
    assert len(pass_res.evidence_ids) == 4
    evs = db.scalars(select(Evidence).where(Evidence.task_id == task_ok.id)).all()
    assert len(evs) == 4

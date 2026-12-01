"""Tests for Tasks 10.5, 10.6, 10.7: autonomous 10-phase loop engine, modes, and stopping conditions."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from approvals import service as approvals
from config import settings
from lib.db import SessionLocal
from main import app
from models.coordination import Approval, WorkflowCheckpoint
from models.comms import Event
from models.project import Project
from models.work import Mission
from orchestrator import loop_engine
from orchestrator.loop_engine import LOOP_PHASES, LoopConfig, PhaseResult

PROJ = "loop-proj"
OPERATOR_HEADERS = {"x-loom-token": settings.api_token}
TABLES = "workflow_checkpoints, approvals, events, kill_switch_state, tasks, missions, projects"


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.add(Project(id=PROJ, name="Loop Project", root_path="/projects/loop", status="active"))
    session.commit()
    yield session
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.commit()
    session.close()


@pytest.mark.parametrize(
    ("mode", "risk_class", "in_policy", "operator_action", "expected_pause"),
    [
        ("manual", "low", True, False, True),
        ("manual", "low", True, True, False),
        ("manual", "high", True, True, False),
        ("assisted", "low", True, False, False),
        ("assisted", "medium", True, False, True),
        ("assisted", "high", True, False, True),
        ("supervised_autonomous", "low", True, False, False),
        ("supervised_autonomous", "medium", True, False, True),
        ("supervised_autonomous", "high", True, False, True),
        ("autonomous_within_policy", "low", True, False, False),
        ("autonomous_within_policy", "medium", True, False, False),
        ("autonomous_within_policy", "medium", False, False, True),
        ("autonomous_within_policy", "high", True, False, True),
    ],
)
def test_autonomy_mode_gating_table(
    mode: str,
    risk_class: str,
    in_policy: bool,
    operator_action: bool,
    expected_pause: bool,
) -> None:
    paused, _ = loop_engine.requires_pause(mode, risk_class, in_policy=in_policy, operator_action=operator_action)
    assert paused is expected_pause


@pytest.mark.parametrize(
    "condition",
    ["budget", "iteration_limit", "no_measurable_progress", "repeated_failure", "kill_switch"],
)
def test_stopping_conditions_escalate_with_summary(db, condition: str) -> None:
    project = db.get(Project, PROJ)
    kill_active = False

    # Isolate each condition so iteration_limit does not mask the others.
    if condition == "no_measurable_progress":
        cfg = LoopConfig(max_iterations=10, no_progress_limit=2, failure_limit=10)
    elif condition == "repeated_failure":
        cfg = LoopConfig(max_iterations=10, no_progress_limit=10, failure_limit=2)
    else:
        cfg = LoopConfig(max_iterations=2, no_progress_limit=2, failure_limit=2)

    if condition == "budget":
        project.budget_cents = 100
        project.budget_spent_cents = 100
        db.commit()
    elif condition == "kill_switch":
        kill_active = True

    loop_engine.start_loop(db, PROJ, goal="Test stopping", mode="autonomous_within_policy", config=cfg, loop_id=f"lp-{condition}")

    def fake_understand(_db, _proj, _state):
        if condition == "repeated_failure":
            return PhaseResult(success=False, summary="boom")
        return PhaseResult(success=True, progress=False, summary="ok")

    def fake_evaluate(_db, _proj, _state):
        if condition == "repeated_failure":
            return PhaseResult(success=False, summary="boom")
        return PhaseResult(success=True, progress=False, remaining_requirements=2, summary="still 2")

    if condition == "repeated_failure":
        # Every phase must fail so failure_streak builds to the limit.
        handlers = {p: lambda _db, _proj, _s: PhaseResult(success=False, summary="boom") for p in LOOP_PHASES}
    elif condition == "no_measurable_progress":
        # No phase may report progress, otherwise no_progress_streak resets.
        handlers = {p: lambda _db, _proj, _s: PhaseResult(success=True, progress=False, summary="ok") for p in LOOP_PHASES}
    else:
        handlers = {"understand": fake_understand, "evaluate": fake_evaluate}
    result = loop_engine.run(
        db,
        PROJ,
        loop_id=f"lp-{condition}",
        handlers=handlers,
        config=cfg,
        kill_switch_checker=(lambda _pid: kill_active),
    )
    assert result["status"] == "escalated"
    assert result["stop_reason"] == condition
    assert result["escalation_summary"]["reason"] == condition
    assert condition in result["escalation_summary"]["summary"]

    esc_events = list(db.scalars(select(Event).where(Event.project_id == PROJ, Event.kind == "attention.loop_escalated")))
    assert len(esc_events) >= 1


def test_full_loop_integration_with_fake_model_and_checkpoints(db) -> None:
    """Run a full 10-phase loop with a fake model, verifying phase checkpoints, approval pause/resume, and completion."""
    cfg = LoopConfig(max_iterations=5, no_progress_limit=3, failure_limit=3)
    loop_id = "lp-full"
    loop_engine.start_loop(db, PROJ, goal="Ship feature X", mode="supervised_autonomous", config=cfg, loop_id=loop_id)

    model_calls: list[str] = []
    remaining = {"count": 1}

    def fake_model(phase: str, state: dict) -> PhaseResult:
        model_calls.append(f"{state['iteration']}:{phase}")
        if phase == "evaluate":
            # First iteration leaves 1 requirement; second iteration completes all requirements.
            if state["iteration"] == 0:
                return PhaseResult(success=True, progress=True, remaining_requirements=remaining["count"], summary="1 left")
            remaining["count"] = 0
            return PhaseResult(success=True, progress=True, remaining_requirements=0, summary="all done")
        if phase == "execute":
            return PhaseResult(success=True, progress=True, summary="implemented")
        return PhaseResult(success=True, progress=False, summary=f"fake {phase}")

    handlers = {p: (lambda _db, _proj, st, ph=p: fake_model(ph, st)) for p in LOOP_PHASES}

    # Runs low-risk phases until 'execute' (medium risk) pauses for approval in supervised_autonomous mode.
    paused = loop_engine.run(db, PROJ, loop_id=loop_id, handlers=handlers, config=cfg)
    assert paused["status"] == "paused"
    assert paused["phase"] == "execute"
    assert paused["approval_id"] is not None

    # Grant the approval and switch to autonomous_within_policy so remaining medium-risk phases run without pausing.
    approvals.decide(db, paused["approval_id"], "grant", decider="operator-1", reason="looks good")
    loop_engine.set_autonomy_mode(db, PROJ, "autonomous_within_policy")

    completed = loop_engine.run(db, PROJ, loop_id=loop_id, handlers=handlers, config=cfg)
    assert completed["status"] == "completed"
    assert completed["completion_report"]["remaining_requirements"] == 0
    assert completed["completion_report"]["iterations_run"] == 2

    recorded_phases = list(
        db.scalars(
            select(WorkflowCheckpoint.phase)
            .where(WorkflowCheckpoint.workflow_type == loop_engine.LOOP_WORKFLOW, WorkflowCheckpoint.workflow_key == loop_id)
            .order_by(WorkflowCheckpoint.id)
        )
    )
    for phase in LOOP_PHASES:
        assert phase in recorded_phases
    assert "completed" in recorded_phases


def test_orchestration_loop_routes(db) -> None:
    """Verify the FastAPI routes for autonomy mode, starting, stepping (manual mode), and status."""
    client = TestClient(app, headers=OPERATOR_HEADERS)

    mode_resp = client.put("/api/orchestrator/loop/mode", json={"project_id": PROJ, "autonomy_mode": "manual"})
    assert mode_resp.status_code == 200
    assert mode_resp.json()["autonomy_mode"] == "manual"

    start_resp = client.post("/api/orchestrator/loop/start", json={"project_id": PROJ, "goal": "Route test", "loop_id": "lp-route"})
    assert start_resp.status_code == 200
    assert start_resp.json()["mode"] == "manual"

    # Without operator_action=True, manual mode must pause before starting understand.
    paused_resp = client.post("/api/orchestrator/loop/step", json={"project_id": PROJ, "loop_id": "lp-route", "operator_action": False})
    assert paused_resp.status_code == 200
    assert paused_resp.json()["status"] == "paused"
    assert paused_resp.json()["pause_reason"] == "manual_mode"

    # With operator_action=True, manual mode advances one phase.
    step_resp = client.post("/api/orchestrator/loop/step", json={"project_id": PROJ, "loop_id": "lp-route", "operator_action": True})
    assert step_resp.status_code == 200
    assert step_resp.json()["phase"] == "research"

    status_resp = client.get("/api/orchestrator/loop/status", params={"project_id": PROJ, "loop_id": "lp-route"})
    assert status_resp.status_code == 200
    assert status_resp.json()["phase"] == "research"


def test_project_autonomy_mode_patch_route(db) -> None:
    """PATCH /api/projects/{id}/autonomy-mode normalizes and persists every canonical mode."""
    client = TestClient(app, headers=OPERATOR_HEADERS)
    for mode in ("manual", "assisted", "supervised_autonomous", "autonomous_within_policy"):
        resp = client.patch(f"/api/projects/{PROJ}/autonomy-mode", json={"autonomy_mode": mode})
        assert resp.status_code == 200
        assert resp.json() == {"project_id": PROJ, "autonomy_mode": mode}
    assert client.patch(f"/api/projects/{PROJ}/autonomy-mode", json={"autonomy_mode": "reckless"}).status_code == 422
    assert client.patch("/api/projects/missing-proj/autonomy-mode", json={"autonomy_mode": "manual"}).status_code == 404


def test_mission_loop_route_reports_phases_and_checkpoints(db) -> None:
    """GET /api/missions/{id}/loop exposes the phase list, state and recorded checkpoints for the stepper."""
    db.add(Mission(id="m-loop", project_id=PROJ, goal="Loop mission", status="planning"))
    db.commit()
    client = TestClient(app, headers=OPERATOR_HEADERS)

    before = client.get("/api/missions/m-loop/loop")
    assert before.status_code == 200
    assert before.json()["started"] is False
    assert before.json()["phases"] == list(LOOP_PHASES)
    assert before.json()["mission_id"] == "m-loop"

    client.post("/api/orchestrator/loop/start", json={"project_id": PROJ, "goal": "g", "autonomy_mode": "manual"})
    client.post("/api/orchestrator/loop/step", json={"project_id": PROJ, "operator_action": True})
    after = client.get("/api/missions/m-loop/loop").json()
    assert after["started"] is True
    assert after["phase"] == "research"
    assert [c["phase"] for c in after["checkpoints"]][0] == "initialized"

    assert client.get("/api/missions/nope/loop").status_code == 404

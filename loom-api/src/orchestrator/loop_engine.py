"""Autonomous 10-phase development loop engine (BR-LOOP-001, Requirements 20.1-20.7)."""
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from approvals import risk as risk_policy
from approvals import service as approvals_service
from killswitch import state as killswitch_state
from lib.exceptions import ValidationFailed
from lib.timeutil import utcnow
from metering import budgets
from models.coordination import Approval, WorkflowCheckpoint
from models.project import Project
from orchestrator import loop_handlers
from services import events, projects as project_service
from workflow import checkpoints

LOOP_WORKFLOW = "loop"
LOOP_PHASES: tuple[str, ...] = (
    "understand",
    "research",
    "requirements",
    "plan",
    "execute",
    "verify",
    "repair",
    "integrate",
    "evaluate",
    "continue",
)
AUTONOMY_MODES: tuple[str, ...] = (
    "manual",
    "assisted",
    "supervised_autonomous",
    "autonomous_within_policy",
)
STOPPING_CONDITIONS: tuple[str, ...] = (
    "budget",
    "iteration_limit",
    "no_measurable_progress",
    "repeated_failure",
    "kill_switch",
)
TERMINAL_STATUSES = frozenset({"completed", "escalated"})

_MODE_ALIASES: dict[str, str] = {
    "manual": "manual",
    "assisted": "assisted",
    "supervised": "supervised_autonomous",
    "supervised_autonomous": "supervised_autonomous",
    "autonomous": "autonomous_within_policy",
    "autonomous_within_policy": "autonomous_within_policy",
}
_DB_MODES: dict[str, str] = {
    "manual": "manual",
    "assisted": "assisted",
    "supervised_autonomous": "supervised",
    "autonomous_within_policy": "autonomous",
}
DEFAULT_PHASE_OPERATIONS: dict[str, str] = {
    "understand": "read_files",
    "research": "research",
    "requirements": "planning",
    "plan": "planning",
    "execute": "source_change",
    "verify": "read_files",
    "repair": "source_change",
    "integrate": "branch_create",
    "evaluate": "research",
    "continue": "planning",
}


@dataclass(frozen=True)
class LoopConfig:
    """Bounds and thresholds for an autonomous loop run."""

    max_iterations: int = 10
    no_progress_limit: int = 3
    failure_limit: int = 3
    actor: str = "orchestrator"


@dataclass
class PhaseResult:
    """Structured outcome returned by a single loop phase handler."""

    success: bool = True
    progress: bool = False
    remaining_requirements: int | None = None
    operation: str | None = None
    risk_class: str | None = None
    in_policy: bool = True
    summary: str = ""
    data: dict[str, Any] = field(default_factory=dict)


PhaseHandler = Callable[[Session, Project, dict[str, Any]], PhaseResult]
PhaseSpec = Callable[[Session, Project, dict[str, Any]], dict[str, Any]]


def normalize_mode(mode: str | None) -> str:
    """Normalize short or canonical autonomy mode names to the 4 canonical values."""
    key = (mode or "supervised_autonomous").strip().lower()
    if key not in _MODE_ALIASES:
        raise ValidationFailed(f"autonomy_mode must be one of {', '.join(AUTONOMY_MODES)}", field="autonomy_mode")
    return _MODE_ALIASES[key]


def db_mode_value(mode: str) -> str:
    """Map canonical autonomy mode to the 20-char Project.autonomy_mode column value."""
    return _DB_MODES[normalize_mode(mode)]


def loop_key_for(project_id: str, loop_id: str | None = None) -> str:
    """Durable workflow key for a project's autonomous loop."""
    return loop_id or f"loop-{project_id}"


def requires_pause(
    mode: str,
    risk_class: str,
    in_policy: bool = True,
    operator_action: bool = False,
) -> tuple[bool, str | None]:
    """Return (should_pause, reason) for a step under the active autonomy mode."""
    canonical = normalize_mode(mode)
    risk = (risk_class or "high").strip().lower()
    if canonical == "manual":
        return (False, None) if operator_action else (True, "manual_mode")
    if canonical in ("assisted", "supervised_autonomous"):
        if risk in ("medium", "high") or not in_policy:
            return True, "approval_required"
        return False, None
    # autonomous_within_policy: pause only for High risk or out-of-policy steps.
    if risk == "high" or not in_policy:
        return True, "approval_required"
    return False, None


def _kill_switch_active(db: Session, project_id: str, checker: Callable[[str], bool] | None) -> bool:
    if checker is not None:
        return bool(checker(project_id))
    snap = killswitch_state.Snapshot(killswitch_state.active_entries(db))
    return snap.block_for(project_id, None) is not None


def _budget_exhausted(db: Session, project: Project) -> bool:
    if project.budget_cents is not None and project.budget_spent_cents >= project.budget_cents:
        return True
    status = budgets.scope_status(db, "project", project.id)
    return bool(status.get("stopped"))


def check_stopping_condition(
    db: Session,
    project: Project,
    state: dict[str, Any],
    config: LoopConfig,
    kill_switch_checker: Callable[[str], bool] | None = None,
) -> str | None:
    """Return the first triggered stopping condition name, or None."""
    if _kill_switch_active(db, project.id, kill_switch_checker):
        return "kill_switch"
    if _budget_exhausted(db, project):
        return "budget"
    if int(state.get("iteration", 0)) >= config.max_iterations:
        return "iteration_limit"
    if int(state.get("no_progress_streak", 0)) >= config.no_progress_limit:
        return "no_measurable_progress"
    if int(state.get("failure_streak", 0)) >= config.failure_limit:
        return "repeated_failure"
    return None


def _base_state(project: Project, loop_key: str, goal: str, config: LoopConfig) -> dict[str, Any]:
    return {
        "loop_id": loop_key,
        "project_id": project.id,
        "goal": goal,
        "mode": normalize_mode(project.autonomy_mode),
        "status": "running",
        "iteration": 0,
        "phase_index": 0,
        "phase": LOOP_PHASES[0],
        "phases_completed": [],
        "failure_streak": 0,
        "no_progress_streak": 0,
        "iteration_progress": False,
        "remaining_requirements": None,
        "last_verify_passed": True,
        "approval_id": None,
        "granted_step": None,
        "pause_reason": None,
        "stop_reason": None,
        "escalation_summary": None,
        "completion_report": None,
        "config": {
            "max_iterations": config.max_iterations,
            "no_progress_limit": config.no_progress_limit,
            "failure_limit": config.failure_limit,
        },
        "updated_at": utcnow().isoformat(),
    }


def _load_state(db: Session, project: Project, loop_key: str, config: LoopConfig) -> dict[str, Any]:
    latest = checkpoints.latest(db, LOOP_WORKFLOW, loop_key)
    if latest is None or not latest.state_json:
        return _base_state(project, loop_key, "", config)
    state = dict(latest.state_json)
    state["mode"] = normalize_mode(project.autonomy_mode)
    return state


def _default_phase_handler(phase: str) -> PhaseHandler:
    def _run(db: Session, project: Project, state: dict[str, Any]) -> PhaseResult:
        raw = loop_handlers.run_default_phase(db, project, state, phase)
        return PhaseResult(
            success=bool(raw.get("success", True)),
            progress=bool(raw.get("progress", False)),
            remaining_requirements=raw.get("remaining_requirements"),
            summary=str(raw.get("summary", "")),
            data=dict(raw.get("data") or {}),
        )
    return _run


def _resolve_pending_approval(db: Session, project: Project, loop_key: str, state: dict[str, Any], actor: str) -> tuple[str, dict[str, Any]]:
    approval_id = state.get("approval_id")
    if not approval_id:
        return "none", state
    row = db.get(Approval, approval_id)
    if row is None or row.decision is None:
        return "pending", state
    checkpoints.settle_pause(db, LOOP_WORKFLOW, loop_key, approval_id, row.decision)
    if row.decision == approvals_service.GRANTED:
        state["approval_id"] = None
        state["pause_reason"] = None
        state["status"] = "running"
        state["granted_step"] = f"{state.get('iteration', 0)}:{state.get('phase')}"
        return "granted", state
    return "denied", _escalate(db, project, loop_key, state, f"approval_{row.decision}", actor)


def set_autonomy_mode(db: Session, project_id: str, mode: str, actor: str = "operator") -> dict[str, Any]:
    """Set and persist the project's autonomy mode."""
    project = project_service.get(db, project_id)
    canonical = normalize_mode(mode)
    project.autonomy_mode = db_mode_value(canonical)
    events.record(
        db,
        "project.autonomy_mode",
        f"{project.name}: autonomy mode set to {canonical}",
        actor=actor,
        project_id=project.id,
        data={"autonomy_mode": canonical},
    )
    db.commit()
    return {"project_id": project.id, "autonomy_mode": canonical}


def start_loop(
    db: Session,
    project_id: str,
    *,
    goal: str = "",
    mode: str | None = None,
    config: LoopConfig | None = None,
    loop_id: str | None = None,
) -> dict[str, Any]:
    """Initialize a new autonomous loop and persist its starting checkpoint."""
    project = project_service.get(db, project_id)
    if mode is not None:
        set_autonomy_mode(db, project_id, mode, actor=(config.actor if config else "operator"))
        db.refresh(project)
    cfg = config or LoopConfig()
    key = loop_key_for(project_id, loop_id)
    state = _base_state(project, key, goal, cfg)
    checkpoints.record(db, LOOP_WORKFLOW, key, "initialized", state)
    db.commit()
    return state


def get_status(db: Session, project_id: str, loop_id: str | None = None) -> dict[str, Any]:
    """Return the latest loop state and recorded checkpoints for a project."""
    project = project_service.get(db, project_id)
    key = loop_key_for(project_id, loop_id)
    return _load_state(db, project, key, LoopConfig())


def loop_view(db: Session, project_id: str, loop_id: str | None = None) -> dict[str, Any]:
    """Loop state plus the ordered phase list and recorded checkpoints, for the console stepper."""
    state = get_status(db, project_id, loop_id)
    key = loop_key_for(project_id, loop_id)
    rows = db.scalars(
        select(WorkflowCheckpoint)
        .where(WorkflowCheckpoint.workflow_type == LOOP_WORKFLOW, WorkflowCheckpoint.workflow_key == key)
        .order_by(WorkflowCheckpoint.id)
    )
    recorded = [{"phase": r.phase, "at": r.created_at.isoformat() if r.created_at else None} for r in rows]
    return {**state, "phases": list(LOOP_PHASES), "started": bool(recorded), "checkpoints": recorded}


_PHASE_EDGES: dict[str, tuple[str, str]] = {
    "understand": ("incoming", "orchestrator:aide"),
    "research": ("incoming", "orchestrator:aide"),
    "requirements": ("incoming", "orchestrator:aide"),
    "plan": ("orchestrator:aide", "orchestrator:aide"),
    "execute": ("orchestrator:aide", "specialists"),
    "verify": ("orchestrator:aide", "checkers_gates"),
    "repair": ("checkers_gates", "specialists"),
    "integrate": ("checkers_gates", "orchestrator:aide"),
    "evaluate": ("orchestrator:aide", "checkers_gates"),
    "continue": ("orchestrator:aide", "incoming"),
}


def _emit_step_trace(
    db: Session,
    project: Project,
    loop_key: str,
    state: dict[str, Any],
    phase: str,
    operation: str,
    risk_class: str,
) -> None:
    source, target = _PHASE_EDGES.get(phase, ("orchestrator:aide", "orchestrator:aide"))
    events.emit(
        db,
        "reasoning",
        {
            "project_id": project.id,
            "loop_id": loop_key,
            "iteration": state.get("iteration", 0),
            "phase": phase,
            "operation": operation,
            "risk_class": risk_class,
            "mode": state.get("mode"),
        },
        event_type=f"reasoning.loop_{phase}",
        project_id=project.id,
    )
    events.emit(
        db,
        "topology_flow",
        {
            "project_id": project.id,
            "source": source,
            "target": target,
            "phase": phase,
            "status": "active",
        },
        event_type=f"topology_flow.loop_{phase}",
        project_id=project.id,
    )


def _apply_approval_gate(
    db: Session,
    project: Project,
    key: str,
    state: dict[str, Any],
    phase: str,
    operation: str,
    risk_class: str,
    in_policy: bool,
    operator_action: bool,
    actor: str,
) -> dict[str, Any] | None:
    step_tag = f"{state.get('iteration', 0)}:{phase}"
    if state.get("granted_step") == step_tag:
        return None
    should_pause, pause_reason = requires_pause(state["mode"], risk_class, in_policy, operator_action)
    if not should_pause:
        return None
    if pause_reason == "manual_mode":
        return _pause_for_operator(db, key, state, phase, pause_reason)
    return _pause_for_approval(db, project, key, state, phase, operation, actor)


def step(
    db: Session,
    project_id: str,
    *,
    loop_id: str | None = None,
    handlers: Mapping[str, PhaseHandler] | None = None,
    step_meta: Mapping[str, dict[str, Any]] | None = None,
    operator_action: bool = False,
    config: LoopConfig | None = None,
    kill_switch_checker: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Execute or gate the current phase of the autonomous loop and persist a checkpoint."""
    project = project_service.get(db, project_id)
    key = loop_key_for(project_id, loop_id)
    state = _load_state(db, project, key, config or LoopConfig())
    saved_cfg = state.get("config") or {}
    cfg = config or LoopConfig(
        max_iterations=int(saved_cfg.get("max_iterations", 10)),
        no_progress_limit=int(saved_cfg.get("no_progress_limit", 3)),
        failure_limit=int(saved_cfg.get("failure_limit", 3)),
    )
    if state.get("status") in TERMINAL_STATUSES:
        return state

    approval_status, state = _resolve_pending_approval(db, project, key, state, cfg.actor)
    if approval_status in ("pending", "denied"):
        return state

    stop_reason = check_stopping_condition(db, project, state, cfg, kill_switch_checker)
    if stop_reason is not None:
        return _escalate(db, project, key, state, stop_reason, cfg.actor)

    phase = LOOP_PHASES[int(state.get("phase_index", 0))]
    meta = dict((step_meta or {}).get(phase, {}))
    operation = str(meta.get("operation") or DEFAULT_PHASE_OPERATIONS[phase])
    risk_class = str(meta.get("risk_class") or risk_policy.classify(db, operation))
    in_policy = bool(meta.get("in_policy", True))

    paused = _apply_approval_gate(
        db, project, key, state, phase, operation, risk_class, in_policy, operator_action, cfg.actor
    )
    if paused is not None:
        return paused

    _emit_step_trace(db, project, key, state, phase, operation, risk_class)
    handler = (handlers or {}).get(phase) or _default_phase_handler(phase)
    outcome = handler(db, project, state)
    return _apply_phase_outcome(db, project, key, state, phase, outcome, cfg)


def run(
    db: Session,
    project_id: str,
    *,
    loop_id: str | None = None,
    handlers: Mapping[str, PhaseHandler] | None = None,
    step_meta: Mapping[str, dict[str, Any]] | None = None,
    operator_action: bool = False,
    config: LoopConfig | None = None,
    kill_switch_checker: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Advance the loop until it pauses, completes, or escalates."""
    cfg = config or LoopConfig()
    max_steps = (cfg.max_iterations + 2) * len(LOOP_PHASES)
    state: dict[str, Any] = {}
    for _ in range(max_steps):
        state = step(
            db,
            project_id,
            loop_id=loop_id,
            handlers=handlers,
            step_meta=step_meta,
            operator_action=operator_action,
            config=cfg,
            kill_switch_checker=kill_switch_checker,
        )
        if state.get("status") in ("paused", "completed", "escalated"):
            return state
    return state


# Terminal-state transitions are kept in a separate module so this file stays
# under the configured line limit. They are imported here (after all names they
# reference are defined) to keep the public API of this module unchanged.
from orchestrator.loop_transitions import (  # noqa: E402
    _apply_phase_outcome,
    _complete,
    _escalate,
    _pause_for_approval,
    _pause_for_operator,
)

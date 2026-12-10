"""Terminal-state transitions for the autonomous loop engine (BR-LOOP-001)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from approvals import service as approvals_service
from lib.timeutil import utcnow
from models.project import Project
from services import events
from workflow import checkpoints

from orchestrator.loop_engine import LOOP_PHASES, LOOP_WORKFLOW, PhaseResult


def _escalate(
    db: Session,
    project: Project,
    loop_key: str,
    state: dict[str, Any],
    reason: str,
    actor: str,
) -> dict[str, Any]:
    summary = (
        f"Loop {loop_key} stopped at iteration {state.get('iteration', 0)} "
        f"phase '{state.get('phase')}' due to {reason}."
    )
    escalation = {
        "reason": reason,
        "summary": summary,
        "iteration": state.get("iteration", 0),
        "phase": state.get("phase"),
        "failure_streak": state.get("failure_streak", 0),
        "no_progress_streak": state.get("no_progress_streak", 0),
        "budget_spent_cents": project.budget_spent_cents,
    }
    state.update({
        "status": "escalated",
        "stop_reason": reason,
        "escalation_summary": escalation,
        "updated_at": utcnow().isoformat(),
    })
    checkpoints.record(db, LOOP_WORKFLOW, loop_key, "escalated", state)
    events.record(
        db,
        "attention.loop_escalated",
        summary,
        actor=actor,
        project_id=project.id,
        data=escalation,
    )
    db.commit()
    return state


def _complete(
    db: Session,
    project: Project,
    loop_key: str,
    state: dict[str, Any],
    actor: str,
) -> dict[str, Any]:
    report = {
        "loop_id": loop_key,
        "project_id": project.id,
        "summary": "All accepted requirements satisfied; loop completed.",
        "iterations_run": int(state.get("iteration", 0)) + 1,
        "phases_completed_count": len(state.get("phases_completed", [])),
        "remaining_requirements": 0,
        "budget_spent_cents": project.budget_spent_cents,
    }
    state.update({
        "status": "completed",
        "phase": "evaluate",
        "remaining_requirements": 0,
        "completion_report": report,
        "updated_at": utcnow().isoformat(),
    })
    checkpoints.record(db, LOOP_WORKFLOW, loop_key, "completed", state)
    events.record(
        db,
        "loop.completed",
        report["summary"],
        actor=actor,
        project_id=project.id,
        data=report,
    )
    db.commit()
    return state


def _pause_for_operator(
    db: Session,
    loop_key: str,
    state: dict[str, Any],
    phase: str,
    reason: str,
) -> dict[str, Any]:
    state.update({
        "status": "paused",
        "pause_reason": reason,
        "phase": phase,
        "updated_at": utcnow().isoformat(),
    })
    checkpoints.record(db, LOOP_WORKFLOW, loop_key, checkpoints.PAUSED, state)
    db.commit()
    return state


def _pause_for_approval(
    db: Session,
    project: Project,
    loop_key: str,
    state: dict[str, Any],
    phase: str,
    operation: str,
    actor: str,
) -> dict[str, Any]:
    row = approvals_service.request(
        db,
        project_id=project.id,
        operation=operation,
        requested_by=actor,
        target=f"loop:{loop_key}:{phase}",
        reason=f"Loop phase '{phase}' requires approval under {state['mode']} mode",
    )
    checkpoints.pause(db, LOOP_WORKFLOW, loop_key, row.id)
    state.update({
        "status": "paused",
        "pause_reason": "approval_required",
        "approval_id": row.id,
        "phase": phase,
        "updated_at": utcnow().isoformat(),
    })
    checkpoints.record(db, LOOP_WORKFLOW, loop_key, checkpoints.PAUSED, state)
    db.commit()
    return state


def _apply_phase_outcome(
    db: Session,
    project: Project,
    loop_key: str,
    state: dict[str, Any],
    phase: str,
    outcome: PhaseResult,
    cfg: Any,
) -> dict[str, Any]:
    state["phases_completed"] = [*state.get("phases_completed", []), f"{state['iteration']}:{phase}"]
    if outcome.data and outcome.data.get("mission_id") and not state.get("mission_id"):
        state["mission_id"] = outcome.data["mission_id"]
    if outcome.remaining_requirements is not None:
        state["remaining_requirements"] = outcome.remaining_requirements
    if outcome.progress:
        state["iteration_progress"] = True
    if not outcome.success:
        state["failure_streak"] = int(state.get("failure_streak", 0)) + 1
        if phase == "verify":
            state["last_verify_passed"] = False
    else:
        state["failure_streak"] = 0
        if phase == "verify":
            state["last_verify_passed"] = True
    state["status"] = "running"
    state["pause_reason"] = None
    state["granted_step"] = None
    state["updated_at"] = utcnow().isoformat()

    if phase == "evaluate" and outcome.remaining_requirements == 0:
        checkpoints.record(
            db, LOOP_WORKFLOW, loop_key, phase,
            {**state, "phase_summary": outcome.summary, "phase_data": outcome.data},
        )
        return _complete(db, project, loop_key, state, cfg.actor)
    if int(state["failure_streak"]) >= cfg.failure_limit:
        checkpoints.record(
            db, LOOP_WORKFLOW, loop_key, phase,
            {**state, "phase_summary": outcome.summary, "phase_data": outcome.data},
        )
        return _escalate(db, project, loop_key, state, "repeated_failure", cfg.actor)

    next_index = (int(state["phase_index"]) + 1) % len(LOOP_PHASES)
    if phase == "continue":
        state["no_progress_streak"] = (
            0 if state.get("iteration_progress") else int(state.get("no_progress_streak", 0)) + 1
        )
        state["iteration_progress"] = False
        state["iteration"] = int(state.get("iteration", 0)) + 1
    state["phase_index"] = next_index
    state["phase"] = LOOP_PHASES[next_index]
    checkpoints.record(
        db, LOOP_WORKFLOW, loop_key, phase,
        {**state, "completed_phase": phase, "phase_summary": outcome.summary, "phase_data": outcome.data},
    )
    db.commit()
    return state

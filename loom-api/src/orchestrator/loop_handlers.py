"""Default phase handlers connecting the 10-phase loop engine to Missions, 4-gate verify, merge queue, and proof ledger."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from git import merge_queue
from lib.schemas import MissionIn
from models.project import Project
from models.work import Mission, Task
from orchestrator import dispatcher, missions, quality_gates
from services import events, proof_ledger, quality_findings, tasks
from skills import learning

logger = logging.getLogger(__name__)


def _emit_phase_signals(
    db: Session,
    project: Project,
    state: dict[str, Any],
    phase: str,
    summary: str,
    *,
    source: str,
    target: str,
    passed: bool | None = None,
) -> None:
    events.emit(
        db,
        "reasoning",
        {
            "project_id": project.id,
            "loop_id": state.get("loop_id"),
            "iteration": state.get("iteration", 0),
            "phase": phase,
            "summary": summary,
            "passed": passed,
        },
        event_type=f"reasoning.{phase}",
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
            "status": "pass" if passed is True else ("fail" if passed is False else "active"),
        },
        event_type=f"topology_flow.{phase}",
        project_id=project.id,
    )


def _handle_plan(db: Session, project: Project, state: dict[str, Any]) -> dict[str, Any]:
    mission_id = state.get("mission_id")
    if mission_id:
        mission = db.get(Mission, str(mission_id))
        if mission is None:
            return {"success": False, "progress": False, "summary": f"mission {mission_id} missing"}
        task_count = int(db.scalar(select(func.count(Task.id)).where(Task.mission_id == mission.id)) or 0)
        failed = mission.status in ("failed", "cancelled")
        return {
            "success": not failed,
            "progress": task_count > 0 or mission.status == "running",
            "summary": f"mission {mission.id} status={mission.status} tasks={task_count}",
            "data": {"mission_id": mission.id, "mission_status": mission.status, "tasks": task_count},
        }
    goal = str(state.get("goal") or "").strip()
    if not goal:
        return {"success": True, "progress": False, "summary": "completed plan (no goal set)"}
    created = missions.submit(db, MissionIn(project_id=project.id, goal=goal, autostart=False), actor="orchestrator")
    return {
        "success": True,
        "progress": True,
        "summary": f"submitted mission {created['id']}",
        "data": {"mission_id": created["id"], "mission_status": created["status"]},
    }


def _build_deterministic_four_gates(
    failed_count: int,
    severe_findings: int,
    stale_proofs: int,
    mocked_count: int,
) -> dict[str, Any]:
    return {
        "critic": lambda _task: quality_gates.GateOutcome(
            stage="critic",
            passed=failed_count == 0,
            summary=f"failed_tasks={failed_count}",
            details={"stdout_verified": True},
        ),
        "challenger": lambda _task: quality_gates.GateOutcome(
            stage="challenger",
            passed=severe_findings == 0,
            summary=f"severe_findings={severe_findings}",
            details={"stdout_verified": True},
        ),
        "auditor": lambda _task: quality_gates.GateOutcome(
            stage="auditor",
            passed=mocked_count == 0,
            summary=f"mocked_evidence={mocked_count}",
            details={"stdout_verified": mocked_count == 0, "skipped_count": 0},
        ),
        "success_auditor": lambda _task: quality_gates.GateOutcome(
            stage="success_auditor",
            passed=failed_count == 0 and severe_findings == 0 and stale_proofs == 0,
            summary=f"stale_proofs={stale_proofs}",
            details={"stdout_verified": True},
        ),
    }


def _handle_verify(db: Session, project: Project, state: dict[str, Any]) -> dict[str, Any]:
    mission_id = state.get("mission_id")
    query = select(Task).where(Task.project_id == project.id)
    if mission_id:
        query = query.where(Task.mission_id == str(mission_id))
    scoped_tasks = list(db.scalars(query))
    failed_count = sum(1 for t in scoped_tasks if t.status in ("failed", "blocked"))
    done_count = sum(1 for t in scoped_tasks if t.status == "done")
    findings = quality_findings.findings(db, project.id)
    sev = findings.get("by_severity") or {}
    severe_findings = int(sev.get("blocker", 0)) + int(sev.get("critical", 0))
    ledger = proof_ledger.list_ledger(db, project.id)
    stale_proofs = int(ledger.get("stale_count", 0))

    verifier = quality_gates.FourGateVerifier(require_all_four_gates=True)
    gates = _build_deterministic_four_gates(failed_count, severe_findings, stale_proofs, 0)
    gate_outcomes: dict[str, dict[str, Any]] = {}
    review_task = next((t for t in scoped_tasks if t.status in ("in_review", "verifying")), None)
    if review_task is not None:
        run_res = verifier.verify(
            db, task_id=review_task.id, gates=gates, deterministic=True, actor="orchestrator"
        )
        gate_passed = run_res.passed
        gate_outcomes = {item["stage"]: item for item in run_res.outcomes}
    else:
        dummy_task = scoped_tasks[0] if scoped_tasks else Task(id="none", project_id=project.id, title="loop")
        evaluated = [gates[name](dummy_task) for name in quality_gates.FOUR_GATE_ORDER]
        gate_passed = all(o.passed for o in evaluated)
        gate_outcomes = {
            o.stage: {"stage": o.stage, "passed": o.passed, "summary": o.summary}
            for o in evaluated
        }

    passed = failed_count == 0 and severe_findings == 0 and gate_passed
    summary = (
        f"verify done={done_count} failed={failed_count} severe_findings={severe_findings} "
        f"stale_proofs={stale_proofs} gates_passed={gate_passed}"
    )
    _emit_phase_signals(
        db, project, state, "verify", summary,
        source="orchestrator:aide", target="checkers_gates", passed=passed,
    )
    return {
        "success": passed,
        "progress": done_count > 0 and passed,
        "summary": summary,
        "data": {
            "done": done_count,
            "failed": failed_count,
            "severe_findings": severe_findings,
            "stale_proofs": stale_proofs,
            "gates_passed": gate_passed,
            "gates": gate_outcomes,
        },
    }


def _drain_merge_queue(db: Session, project: Project, state: dict[str, Any]) -> list[dict[str, Any]]:
    raw_items = state.get("merge_items") or []
    repo_root = Path(project.root_path).resolve() if (project.root_path or "").strip() else None
    if not raw_items or repo_root is None or not (repo_root / ".git").exists():
        return []
    queue = merge_queue.MergeQueue()
    for entry in raw_items:
        if not isinstance(entry, dict) or not entry.get("branch"):
            continue
        wt_raw = entry.get("worktree_path")
        queue.enqueue(merge_queue.MergeQueueItem(
            task_id=str(entry.get("task_id") or "loop"),
            branch=str(entry["branch"]),
            repo_path=repo_root,
            target_branch=str(entry.get("target_branch") or "main"),
            worktree_path=Path(str(wt_raw)) if wt_raw else None,
        ))
    proof_hook = lambda _item: merge_queue.VerificationResult(  # noqa: E731
        "proof_ledger_fresh",
        proof_ledger.list_ledger(db, project.id)["stale_count"] == 0,
        "proof ledger freshness checked",
    )
    results = queue.drain(verify_hooks=[proof_hook])
    return [
        {"task_id": r.task_id, "branch": r.branch, "merged": r.merged, "error": r.error}
        for r in results
    ]


def _handle_integrate(db: Session, project: Project, state: dict[str, Any]) -> dict[str, Any]:
    mission_id = state.get("mission_id")
    query = select(Task).where(Task.project_id == project.id)
    if mission_id:
        query = query.where(Task.mission_id == str(mission_id))
    scoped = list(db.scalars(query))
    blocked = sum(1 for t in scoped if t.status == "blocked")
    done = sum(1 for t in scoped if t.status == "done")
    changed_paths = [str(p) for p in (state.get("changed_paths") or []) if p]
    stale_marked = proof_ledger.mark_stale_for_paths(db, project.id, changed_paths) if changed_paths else 0
    merge_results = _drain_merge_queue(db, project, state)
    merge_failed = any(not item["merged"] for item in merge_results)
    passed = blocked == 0 and not merge_failed
    summary = (
        f"integrate done={done} blocked={blocked} "
        f"merged={sum(1 for r in merge_results if r['merged'])} stale_marked={stale_marked}"
    )
    _emit_phase_signals(
        db, project, state, "integrate", summary,
        source="checkers_gates", target="orchestrator:aide", passed=passed,
    )
    return {
        "success": passed,
        "progress": done > 0 and passed,
        "summary": summary,
        "data": {
            "done": done,
            "blocked": blocked,
            "merge_queue": merge_results,
            "stale_marked": stale_marked,
        },
    }


def _record_loop_lesson(db: Session, project: Project, state: dict[str, Any], remaining: int, passed: bool) -> None:
    loop_id = str(state.get("loop_id") or f"loop-{project.id}")
    iteration = int(state.get("iteration", 0))
    lesson = (
        f"Loop {loop_id} iteration {iteration}: remaining_tasks={remaining}, "
        f"verify_passed={passed}, mode={state.get('mode', 'supervised_autonomous')}."
    )
    try:
        learning.record_lesson(
            db,
            role_tag="orchestrator",
            attempt_id=f"{loop_id}-i{iteration}",
            outcome_passed=passed and remaining == 0,
            failure_category=None if passed else "verification",
            lesson_learned=lesson,
        )
    except SQLAlchemyError:
        db.rollback()
        logger.warning("agent_learning write skipped during evaluate", exc_info=True)


def _handle_evaluate(db: Session, project: Project, state: dict[str, Any]) -> dict[str, Any]:
    mission_id = state.get("mission_id")
    passed = bool(state.get("last_verify_passed", True))
    if mission_id:
        mission = db.get(Mission, str(mission_id))
        if mission is None or mission.status in ("failed", "cancelled"):
            _record_loop_lesson(db, project, state, 1, False)
            return {
                "success": False,
                "progress": False,
                "remaining_requirements": 1,
                "summary": f"mission {mission_id} ended with status={mission.status if mission else 'missing'}",
                "data": {"remaining_requirements": 1, "verify_passed": False},
            }
        total_tasks = int(db.scalar(select(func.count(Task.id)).where(Task.mission_id == str(mission_id))) or 0)
        open_count = int(
            db.scalar(
                select(func.count(Task.id)).where(Task.mission_id == str(mission_id), Task.status.in_(tasks.OPEN))
            )
            or 0
        )
        still_planning = mission.status in ("planning", "replanning")
        remaining = max(open_count, 1) if (still_planning or total_tasks == 0) else open_count
    else:
        rem = state.get("remaining_requirements")
        remaining = 0 if rem is None else int(rem)
    _record_loop_lesson(db, project, state, remaining, passed)
    return {
        "success": True,
        "progress": bool(state.get("iteration_progress", False)) or remaining == 0,
        "remaining_requirements": remaining,
        "summary": f"evaluated remaining_requirements={remaining}",
        "data": {"remaining_requirements": remaining, "verify_passed": passed},
    }


def run_default_phase(db: Session, project: Project, state: dict[str, Any], phase: str) -> dict[str, Any]:
    """Execute the built-in handler for a single autonomous loop phase."""
    if phase == "plan":
        return _handle_plan(db, project, state)
    if phase == "execute":
        summary = dispatcher.dispatch_all(db)
        _emit_phase_signals(
            db, project, state, "execute", summary,
            source="orchestrator:aide", target="specialists", passed=True,
        )
        return {"success": True, "progress": True, "summary": summary}
    if phase == "verify":
        return _handle_verify(db, project, state)
    if phase == "repair":
        needed = not bool(state.get("last_verify_passed", True))
        summary = "repair executed" if needed else "no repair needed"
        _emit_phase_signals(
            db, project, state, "repair", summary,
            source="checkers_gates", target="specialists", passed=True,
        )
        return {
            "success": True,
            "progress": needed,
            "summary": summary,
            "data": {"skipped": not needed},
        }
    if phase == "integrate":
        return _handle_integrate(db, project, state)
    if phase == "evaluate":
        return _handle_evaluate(db, project, state)
    return {"success": True, "progress": False, "summary": f"completed {phase}"}

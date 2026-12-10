"""Default phase handlers connecting the 10-phase loop engine to Missions, verification, and learning."""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from lib.schemas import MissionIn
from models.project import Project
from models.work import Mission, Task
from orchestrator import dispatcher, missions
from services import quality_findings, tasks
from skills import learning

logger = logging.getLogger(__name__)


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
    passed = failed_count == 0 and severe_findings == 0
    return {
        "success": passed,
        "progress": done_count > 0 and passed,
        "summary": f"verify done={done_count} failed={failed_count} severe_findings={severe_findings}",
        "data": {"done": done_count, "failed": failed_count, "severe_findings": severe_findings},
    }


def _handle_integrate(db: Session, project: Project, state: dict[str, Any]) -> dict[str, Any]:
    mission_id = state.get("mission_id")
    query = select(Task).where(Task.project_id == project.id)
    if mission_id:
        query = query.where(Task.mission_id == str(mission_id))
    scoped = list(db.scalars(query))
    blocked = sum(1 for t in scoped if t.status == "blocked")
    done = sum(1 for t in scoped if t.status == "done")
    return {
        "success": blocked == 0,
        "progress": done > 0 and blocked == 0,
        "summary": f"integrate done={done} blocked={blocked}",
        "data": {"done": done, "blocked": blocked},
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
        return {"success": True, "progress": True, "summary": summary}
    if phase == "verify":
        return _handle_verify(db, project, state)
    if phase == "repair":
        needed = not bool(state.get("last_verify_passed", True))
        return {
            "success": True,
            "progress": needed,
            "summary": "repair executed" if needed else "no repair needed",
            "data": {"skipped": not needed},
        }
    if phase == "integrate":
        return _handle_integrate(db, project, state)
    if phase == "evaluate":
        return _handle_evaluate(db, project, state)
    return {"success": True, "progress": False, "summary": f"completed {phase}"}

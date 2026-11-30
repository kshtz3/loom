"""Checkpointed mission planning (BR-WF-001, D-04).

Planning runs model inference outside any transaction, so a mission can be cancelled, or the job marker
can go stale, while a plan is in flight. Three rules keep that safe:
- a started checkpoint marks a plan as in flight for the scheduler leader until its deadline, so a re-claimed
  job does not plan the same mission twice; a marker left by an earlier leader (a different lease token)
  counts as dead and the plan resumes at once after a restart or failover;
- the plan result is applied once per round through an idempotent step stored in the same transaction
  as the Task rows and the mission status change;
- a late result is discarded when the mission is no longer planning, under the mission row lock that
  cancel also takes, so cancel always wins.
"""
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.timeutil import new_id, utcnow
from models.comms import Decision
from models.work import Mission
from orchestrator import llm, planner
from lib import leader
from services import events
from workflow import checkpoints

logger = logging.getLogger(__name__)
LEASE_MARGIN_SECONDS = 60
OPEN_STATUSES = ("planning", "replanning")


def kind_of(mission: Mission) -> str:
    return "replan" if mission.status == "replanning" else "plan"


def round_key(mission: Mission, kind: str) -> str:
    """One planning round per kind and replan count, so a replan never collides with the first plan."""
    return f"{kind}:{mission.replans}"


def in_flight(owner: str, deadline_ts: float, now_ts: float) -> bool:
    """True while the current scheduler leader (the lease token) is still planning and inside its deadline."""
    return owner == leader.owner_id() and deadline_ts > now_ts


def _marker_in_flight(db: Session, mission: Mission, kind: str, now_ts: float) -> bool:
    row = checkpoints.get_step(db, checkpoints.MISSION, mission.id, f"{round_key(mission, kind)}:started")
    if row is None:
        return False
    state = row.state_json or {}
    return in_flight(str(state.get("owner", "")), float(state.get("deadline_ts", 0)), now_ts)


def _stamp(db: Session, mission: Mission, kind: str, deadline_ts: float) -> None:
    step = f"{round_key(mission, kind)}:started"
    row, _ = checkpoints.once(db, checkpoints.MISSION, mission.id, "planning", step)
    row.state_json = {"owner": leader.owner_id(), "deadline_ts": deadline_ts, "kind": kind}


def begin(db: Session, timeout_seconds: int) -> tuple[Mission, str] | None:
    """Pick the oldest mission that needs planning and is not already being planned, and mark it started."""
    now_ts = utcnow().timestamp()
    query = (select(Mission).where(Mission.status.in_(OPEN_STATUSES)).order_by(Mission.created_at)
             .with_for_update(skip_locked=True))
    for mission in db.scalars(query):
        kind = kind_of(mission)
        if checkpoints.is_cancelled(db, checkpoints.MISSION, mission.id) or _marker_in_flight(db, mission, kind, now_ts):
            continue
        _stamp(db, mission, kind, now_ts + timeout_seconds + LEASE_MARGIN_SECONDS)
        return mission, kind
    return None


def release(db: Session, mission_id: str, kind: str) -> None:
    """Drop the in-flight marker after a deferred or failed attempt so the next tick may retry."""
    mission = db.get(Mission, mission_id)
    if mission is not None and mission.status in OPEN_STATUSES:
        _stamp(db, mission, kind, 0.0)


def _apply(db: Session, mission: Mission, data: dict[str, Any], result: llm.LLMResult, comps: list[str],
           kind: str) -> int:
    created = planner.apply_plan(db, mission, data, result, comps, kind)
    mission.status = "running"
    if kind == "replan":
        mission.replans += 1
    return created


def apply_result(db: Session, mission_id: str, kind: str, data: dict[str, Any], result: llm.LLMResult,
                 comps: list[str]) -> int | None:
    """Apply a finished plan once. None means the result was discarded because the mission moved on."""
    mission = db.get(Mission, mission_id, with_for_update=True)
    if (mission is None or mission.status not in OPEN_STATUSES
            or not checkpoints.accepts_late_write(db, checkpoints.MISSION, mission_id)):
        if mission is not None:
            events.record(db, "mission.plan_discarded", "Late plan result discarded", actor="orchestrator",
                          project_id=mission.project_id, data={"mission_id": mission_id, "status": mission.status})
        return None
    step = f"{round_key(mission, kind)}:applied"
    created = checkpoints.run_step(db, checkpoints.MISSION, mission_id, step,
                                   lambda: _apply(db, mission, data, result, comps, kind), phase="planned")
    return int(created or 0)


def fail(db: Session, mission_id: str, kind: str, model: str, reason: str) -> bool:
    """Record a planning failure unless the mission was cancelled or settled meanwhile."""
    mission = db.get(Mission, mission_id, with_for_update=True)
    if mission is None or mission.status not in OPEN_STATUSES:
        return False
    mission.error = reason[:4000]
    mission.status = "failed" if kind == "plan" else "completed_with_failures"
    checkpoints.record(db, checkpoints.MISSION, mission_id, mission.status, {"reason": reason[:200]})
    db.add(Decision(id=new_id("d"), project_id=mission.project_id, kind=kind, model=model, error=reason[:4000]))
    events.record(db, "attention.plan_failed", f"Orchestrator could not {kind} mission: {reason[:200]}",
                  actor="orchestrator", project_id=mission.project_id, data={"mission_id": mission_id})
    return True

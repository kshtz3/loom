"""Orchestrator status, model selection, chat, decisions, immediate dispatch and loop cycles."""
import asyncio
import re
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.db import get_db, session_scope
from lib.schemas import ChatIn
from lib.timeutil import utcnow
from models.comms import Decision
from orchestrator import capacity, chat, dispatcher, llm, loop_engine, policy, watchdog
from scheduler import engine
from services import settings_store, system
from services.serialize import decision_json

router = APIRouter(prefix="/api/orchestrator", tags=["orchestrator"])
_DISPATCH_COUNT_RE = re.compile(r"\b(runs|ide|sandbox)=(\d+)")


class LoopStartIn(BaseModel):
    project_id: str
    goal: str = ""
    autonomy_mode: str | None = None
    max_iterations: int = Field(default=10, ge=1, le=100)
    no_progress_limit: int = Field(default=3, ge=1, le=20)
    failure_limit: int = Field(default=3, ge=1, le=20)
    loop_id: str | None = None


class LoopStepIn(BaseModel):
    project_id: str
    loop_id: str | None = None
    operator_action: bool = False


class AutonomyModeIn(BaseModel):
    project_id: str
    autonomy_mode: str


class DispatchIn(BaseModel):
    """Optional scope hint for immediate orchestrator dispatch."""

    project_id: str | None = Field(default=None, max_length=64)


class OrchestratorStatusOut(BaseModel):
    """Orchestrator health, active model, policy rules, and capacity snapshot."""

    model_config = ConfigDict(extra="allow")

    model: str
    health: dict[str, Any]
    policy_version: str
    policy: dict[str, Any] | str
    plan_rules: dict[str, Any] | str
    capacity: dict[str, Any]


class DynamicDictOut(BaseModel):
    """Typed dictionary response model for dynamic orchestrator payloads."""

    model_config = ConfigDict(extra="allow")


class CycleOut(BaseModel):
    """Response after queuing an orchestrator cycle."""

    queued: bool


class DispatchOut(BaseModel):
    """Immediate watchdog sweep + task dispatch summary and live capacity snapshot."""

    watchdog: str
    dispatch: str
    runs_started: int = 0
    ide_assigned: int = 0
    sandbox_started: int = 0
    blocked_reason: str | None = None
    project_id: str | None = None
    capacity: dict[str, Any]
    dispatched_at: str


def _actor(request: Request) -> str:
    principal = getattr(request.state, "principal", None)
    return principal.user_id if principal is not None else "operator"


def _parse_dispatch_counts(summary: str) -> tuple[int, int, int, str | None]:
    counts = {match.group(1): int(match.group(2)) for match in _DISPATCH_COUNT_RE.finditer(summary)}
    blocked = summary if summary.startswith(("dispatch refused:", "kill switch ")) else None
    return counts.get("runs", 0), counts.get("ide", 0), counts.get("sandbox", 0), blocked


@router.get(
    "/status",
    response_model=OrchestratorStatusOut,
    summary="Get orchestrator model, policy and capacity status",
)
def orchestrator_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    model = str(settings_store.get(db, "orchestrator_model"))
    return {
        "model": model,
        "health": system.ollama_status(model),
        "policy_version": policy.POLICY_VERSION,
        "policy": policy.POLICY,
        "plan_rules": policy.PLAN_RULES,
        "capacity": capacity.snapshot(db),
    }


@router.get(
    "/models",
    response_model=list[DynamicDictOut],
    summary="List available orchestrator models",
)
def models() -> list[dict[str, Any]]:
    return llm.list_models()


@router.get(
    "/chat",
    response_model=list[DynamicDictOut],
    summary="Get orchestrator chat history",
)
def chat_history(project_id: str | None = None, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return chat.history(db, project_id)


def _chat(body: ChatIn) -> dict[str, Any]:
    with session_scope() as db:
        return chat.reply(db, body.project_id, body.message)


@router.post(
    "/chat",
    response_model=DynamicDictOut,
    summary="Send a message to the orchestrator chat",
)
async def chat_send(body: ChatIn) -> dict[str, Any]:
    return await asyncio.to_thread(_chat, body)


@router.get(
    "/decisions",
    response_model=list[DynamicDictOut],
    summary="List recent orchestrator decisions",
)
def decisions(
    project_id: str | None = None, limit: int = 30, db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    query = select(Decision).order_by(Decision.created_at.desc()).limit(min(limit, 200))
    if project_id:
        query = query.where(Decision.project_id == project_id)
    return [decision_json(d) for d in db.scalars(query)]


@router.post(
    "/cycle",
    response_model=CycleOut,
    summary="Queue an immediate orchestrator cycle",
)
def run_cycle() -> dict[str, bool]:
    for name in ("watchdog", "mission_planner", "dispatcher", "mission_monitor"):
        engine.run_now(name)
    return {"queued": True}


@router.post(
    "/dispatch",
    response_model=DispatchOut,
    summary="Run watchdog sweep and immediate task dispatch, returning summary and live capacity",
)
def dispatch_now(
    body: DispatchIn | None = Body(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run watchdog.sweep and dispatcher.dispatch_all immediately and report capacity."""
    watchdog_summary = watchdog.sweep(db)
    dispatch_summary = dispatcher.dispatch_all(db)
    runs_started, ide_assigned, sandbox_started, blocked = _parse_dispatch_counts(dispatch_summary)
    return {
        "watchdog": watchdog_summary,
        "dispatch": dispatch_summary,
        "runs_started": runs_started,
        "ide_assigned": ide_assigned,
        "sandbox_started": sandbox_started,
        "blocked_reason": blocked,
        "project_id": body.project_id if body is not None else None,
        "capacity": capacity.snapshot(db),
        "dispatched_at": utcnow().isoformat(),
    }


@router.post(
    "/loop/start",
    response_model=DynamicDictOut,
    summary="Start a 10-phase autonomous loop for a project",
)
def loop_start(body: LoopStartIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    cfg = loop_engine.LoopConfig(
        max_iterations=body.max_iterations,
        no_progress_limit=body.no_progress_limit,
        failure_limit=body.failure_limit,
        actor=_actor(request),
    )
    return loop_engine.start_loop(
        db,
        body.project_id,
        goal=body.goal,
        mode=body.autonomy_mode,
        config=cfg,
        loop_id=body.loop_id,
    )


@router.post(
    "/loop/step",
    response_model=DynamicDictOut,
    summary="Advance the autonomous loop by one phase",
)
def loop_step(body: LoopStepIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    return loop_engine.step(
        db,
        body.project_id,
        loop_id=body.loop_id,
        operator_action=body.operator_action,
        config=loop_engine.LoopConfig(actor=_actor(request)),
    )


@router.post(
    "/loop/run",
    response_model=DynamicDictOut,
    summary="Run the autonomous loop until paused, completed, or escalated",
)
def loop_run(body: LoopStepIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    return loop_engine.run(
        db,
        body.project_id,
        loop_id=body.loop_id,
        operator_action=body.operator_action,
        config=loop_engine.LoopConfig(actor=_actor(request)),
    )


@router.get(
    "/loop/status",
    response_model=DynamicDictOut,
    summary="Get autonomous loop status and checkpoints for a project",
)
def loop_status(
    project_id: str, loop_id: str | None = None, db: Session = Depends(get_db)
) -> dict[str, Any]:
    return loop_engine.get_status(db, project_id, loop_id=loop_id)


@router.put(
    "/loop/mode",
    response_model=DynamicDictOut,
    summary="Set the autonomy mode for a project",
)
def loop_set_mode(
    body: AutonomyModeIn, request: Request, db: Session = Depends(get_db)
) -> dict[str, Any]:
    return loop_engine.set_autonomy_mode(
        db, body.project_id, body.autonomy_mode, actor=_actor(request)
    )

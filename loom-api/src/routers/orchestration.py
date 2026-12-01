"""Orchestrator status, model selection, chat, decisions and manual cycles."""
import asyncio

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.db import get_db, session_scope
from lib.schemas import ChatIn
from services.serialize import decision_json
from models.comms import Decision
from orchestrator import capacity, chat, llm, loop_engine, policy
from scheduler import engine
from services import settings_store, system

router = APIRouter(prefix="/api/orchestrator", tags=["orchestrator"])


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


def _actor(request: Request) -> str:
    principal = getattr(request.state, "principal", None)
    return principal.user_id if principal is not None else "operator"


@router.get("/status", summary="Get orchestrator model, policy and capacity status")
def orchestrator_status(db: Session = Depends(get_db)) -> dict:
    model = str(settings_store.get(db, "orchestrator_model"))
    return {"model": model, "health": system.ollama_status(model), "policy_version": policy.POLICY_VERSION,
            "policy": policy.POLICY, "plan_rules": policy.PLAN_RULES, "capacity": capacity.snapshot(db)}


@router.get("/models", summary="List available orchestrator models")
def models() -> list[dict]:
    return llm.list_models()


@router.get("/chat", summary="Get orchestrator chat history")
def chat_history(project_id: str | None = None, db: Session = Depends(get_db)) -> list[dict]:
    return chat.history(db, project_id)


def _chat(body: ChatIn) -> dict:
    with session_scope() as db:
        return chat.reply(db, body.project_id, body.message)


@router.post("/chat", summary="Send a message to the orchestrator chat")
async def chat_send(body: ChatIn) -> dict:
    return await asyncio.to_thread(_chat, body)


@router.get("/decisions", summary="List recent orchestrator decisions")
def decisions(project_id: str | None = None, limit: int = 30, db: Session = Depends(get_db)) -> list[dict]:
    query = select(Decision).order_by(Decision.created_at.desc()).limit(min(limit, 200))
    if project_id:
        query = query.where(Decision.project_id == project_id)
    return [decision_json(d) for d in db.scalars(query)]


@router.post("/cycle", summary="Queue an immediate orchestrator cycle")
def run_cycle() -> dict:
    for name in ("watchdog", "mission_planner", "dispatcher", "mission_monitor"):
        engine.run_now(name)
    return {"queued": True}


@router.post("/loop/start", summary="Start a 10-phase autonomous loop for a project")
def loop_start(body: LoopStartIn, request: Request, db: Session = Depends(get_db)) -> dict:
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


@router.post("/loop/step", summary="Advance the autonomous loop by one phase")
def loop_step(body: LoopStepIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return loop_engine.step(
        db,
        body.project_id,
        loop_id=body.loop_id,
        operator_action=body.operator_action,
        config=loop_engine.LoopConfig(actor=_actor(request)),
    )


@router.post("/loop/run", summary="Run the autonomous loop until paused, completed, or escalated")
def loop_run(body: LoopStepIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return loop_engine.run(
        db,
        body.project_id,
        loop_id=body.loop_id,
        operator_action=body.operator_action,
        config=loop_engine.LoopConfig(actor=_actor(request)),
    )


@router.get("/loop/status", summary="Get autonomous loop status and checkpoints for a project")
def loop_status(project_id: str, loop_id: str | None = None, db: Session = Depends(get_db)) -> dict:
    return loop_engine.get_status(db, project_id, loop_id=loop_id)


@router.put("/loop/mode", summary="Set the autonomy mode for a project")
def loop_set_mode(body: AutonomyModeIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return loop_engine.set_autonomy_mode(db, body.project_id, body.autonomy_mode, actor=_actor(request))

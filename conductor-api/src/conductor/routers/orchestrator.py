"""Orchestrator status, model selection, chat, decisions and manual cycles."""
import asyncio

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from conductor.lib.db import get_db, session_scope
from conductor.lib.schemas import ChatIn
from conductor.lib.serialize import decision_json
from conductor.models import Decision
from conductor.orchestrator import capacity, chat, llm, policy
from conductor.scheduler import engine
from conductor.services import settings_store, system

router = APIRouter(prefix="/api/orchestrator", tags=["orchestrator"])


@router.get("/status")
def orchestrator_status(db: Session = Depends(get_db)) -> dict:
    model = str(settings_store.get(db, "orchestrator_model"))
    return {"model": model, "health": system.ollama_status(model), "policy_version": policy.POLICY_VERSION,
            "policy": policy.POLICY, "plan_rules": policy.PLAN_RULES, "capacity": capacity.snapshot(db)}


@router.get("/models")
def models() -> list[dict]:
    return llm.list_models()


@router.get("/chat")
def chat_history(project_id: str | None = None, db: Session = Depends(get_db)) -> list[dict]:
    return chat.history(db, project_id)


def _chat(body: ChatIn) -> dict:
    with session_scope() as db:
        return chat.reply(db, body.project_id, body.message)


@router.post("/chat")
async def chat_send(body: ChatIn) -> dict:
    return await asyncio.to_thread(_chat, body)


@router.get("/decisions")
def decisions(project_id: str | None = None, limit: int = 30, db: Session = Depends(get_db)) -> list[dict]:
    query = select(Decision).order_by(Decision.created_at.desc()).limit(min(limit, 200))
    if project_id:
        query = query.where(Decision.project_id == project_id)
    return [decision_json(d) for d in db.scalars(query)]


@router.post("/cycle")
def run_cycle() -> dict:
    for name in ("watchdog", "mission_planner", "dispatcher", "mission_monitor"):
        engine.run_now(name)
    return {"queued": True}

"""Agent registry and controls."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from conductor.lib.db import get_db
from conductor.lib.schemas import AgentIn, AgentPatch
from conductor.services import agents, messages, tasks

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.get("")
def list_agents(db: Session = Depends(get_db)) -> list[dict]:
    return agents.list_all(db)


@router.post("")
def register_agent(body: AgentIn, db: Session = Depends(get_db)) -> dict:
    return agents.register(db, body)


@router.get("/{agent_id}")
def get_agent(agent_id: str, db: Session = Depends(get_db)) -> dict:
    row = agents.get(db, agent_id)
    return {**agents.view(db, row), "tasks": tasks.list_tasks(db, agent_id=agent_id, limit=50)}


@router.patch("/{agent_id}")
def update_agent(agent_id: str, body: AgentPatch, db: Session = Depends(get_db)) -> dict:
    return agents.update(db, agent_id, body)


@router.delete("/{agent_id}")
def remove_agent(agent_id: str, db: Session = Depends(get_db)) -> dict:
    agents.remove(db, agent_id)
    return {"removed": agent_id}


@router.post("/{agent_id}/heartbeat")
def heartbeat(agent_id: str, db: Session = Depends(get_db)) -> dict:
    return agents.heartbeat(db, agent_id)


@router.get("/{agent_id}/inbox")
def inbox(agent_id: str, db: Session = Depends(get_db)) -> list[dict]:
    agents.get(db, agent_id)
    return messages.inbox(db, agent_id)

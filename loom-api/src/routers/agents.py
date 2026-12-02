"""Agent registry and controls."""
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.schemas import AgentCloneIn, AgentIn, AgentPatch
from services import agent_control, agents, messages, tasks
from swarm import spawn_guard

router = APIRouter(prefix="/api/agents", tags=["agents"])


class SpawnSubAgentIn(BaseModel):
    """Request body for spawning a sub-agent under an existing parent agent."""

    parent_token: str = Field(min_length=1)
    role_id: str | None = Field(default=None, max_length=64)
    task_id: str | None = Field(default=None, max_length=32)
    requested_tool_groups: list[str] = Field(default_factory=list)
    credential_pool_id: str | None = Field(default=None, max_length=64)
    display_name: str | None = Field(default=None, max_length=120)
    runtime: str = Field(default="loom_agent", max_length=20)
    model: str = Field(default="", max_length=120)
    ttl_seconds: int | None = Field(default=None, gt=0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)


class SpawnSubAgentOut(BaseModel):
    """Response payload for a newly spawned sub-agent."""

    agent: dict
    token: str
    decision: dict


class StopSubAgentsOut(BaseModel):
    """Summary of cascade-stopped sub-agents and revoked tokens."""

    parent_agent_id: str
    stopped_agent_ids: list[str]
    revoked_tokens: int


class ReassignIn(BaseModel):
    """Move one task from this agent to another agent of the same project."""

    task_id: str = Field(min_length=1, max_length=32)
    target_agent_id: str = Field(min_length=1, max_length=64)


class ContextIn(BaseModel):
    """An operator note delivered to the agent inbox."""

    note: str = Field(min_length=1, max_length=20000)
    task_id: str | None = Field(default=None, max_length=32)


class SubAgentCostOut(BaseModel):
    """Aggregated token and cost roll-up across parent, descendants, and Missions."""

    parent_agent_id: str
    descendant_agent_ids: list[str]
    calls: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cost_microcents: int
    cost_cents: int
    cost_usd: float
    by_agent: dict[str, dict]
    by_mission: dict[str, dict]


@router.get("", summary="List all registered agents")
def list_agents(db: Session = Depends(get_db)) -> list[dict]:
    return agents.list_all(db)


@router.post("", summary="Register a new agent")
def register_agent(body: AgentIn, db: Session = Depends(get_db)) -> dict:
    return agents.register(db, body)


@router.get("/{agent_id}", summary="Get agent details and recent tasks")
def get_agent(agent_id: str, db: Session = Depends(get_db)) -> dict:
    row = agents.get(db, agent_id)
    return {**agents.view(db, row), "tasks": tasks.list_tasks(db, agent_id=agent_id, limit=50)}


@router.patch("/{agent_id}", summary="Update an agent")
def update_agent(agent_id: str, body: AgentPatch, db: Session = Depends(get_db)) -> dict:
    return agents.update(db, agent_id, body)


@router.delete("/{agent_id}", summary="Remove an agent")
def remove_agent(agent_id: str, db: Session = Depends(get_db)) -> dict:
    agents.remove(db, agent_id)
    return {"removed": agent_id}


@router.post("/{agent_id}/clone", status_code=201, response_model=dict,
             summary="Create a new agent with the profile of an existing one")
def clone_agent(agent_id: str, body: AgentCloneIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return agents.clone(db, agent_id, body, _actor(request))
@router.post("/{agent_id}/retire", response_model=dict, summary="Retire an agent that has no active work")
def retire_agent(agent_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    return agents.retire(db, agent_id, _actor(request))
@router.post("/{agent_id}/heartbeat", summary="Record an agent heartbeat")
def heartbeat(agent_id: str, db: Session = Depends(get_db)) -> dict:
    return agents.heartbeat(db, agent_id)


@router.get("/{agent_id}/inbox", summary="List unread messages in an agent inbox")
def inbox(agent_id: str, db: Session = Depends(get_db)) -> list[dict]:
    agents.get(db, agent_id)
    return messages.inbox(db, agent_id)


@router.post(
    "/{agent_id}/spawn",
    status_code=201,
    response_model=SpawnSubAgentOut,
    summary="Spawn a bounded sub-agent with a narrowed Session_Token",
)
def spawn_sub_agent_route(
    agent_id: str,
    body: SpawnSubAgentIn,
    db: Session = Depends(get_db),
) -> SpawnSubAgentOut:
    parent = agents.get(db, agent_id)
    result = spawn_guard.spawn_sub_agent(
        db,
        parent_agent=parent,
        parent_token=body.parent_token,
        role_id=body.role_id,
        task_id=body.task_id,
        requested_tool_groups=body.requested_tool_groups,
        credential_pool_id=body.credential_pool_id,
        display_name=body.display_name,
        runtime=body.runtime,
        model=body.model,
        ttl_seconds=body.ttl_seconds,
        estimated_cost_usd=body.estimated_cost_usd,
    )
    return SpawnSubAgentOut(
        agent=agents.view(db, result.agent),
        token=result.token,
        decision=result.decision.to_dict(),
    )


@router.post(
    "/{agent_id}/sub-agents/stop",
    response_model=StopSubAgentsOut,
    summary="Stop all descendant sub-agents and revoke their Session_Tokens",
)
def stop_sub_agents_route(
    agent_id: str,
    db: Session = Depends(get_db),
) -> StopSubAgentsOut:
    agents.get(db, agent_id)
    summary = spawn_guard.stop_sub_agents(db, parent_agent_id=agent_id)
    return StopSubAgentsOut(**summary)


@router.get(
    "/{agent_id}/sub-agents/cost",
    response_model=SubAgentCostOut,
    summary="Roll up token and cost usage from descendant sub-agents",
)
def sub_agent_cost_route(
    agent_id: str,
    db: Session = Depends(get_db),
) -> SubAgentCostOut:
    agents.get(db, agent_id)
    return SubAgentCostOut(**spawn_guard.roll_up_sub_agent_cost(db, parent_agent_id=agent_id))


def _actor(request: Request) -> str:
    return request.state.principal.user_id


@router.get("/{agent_id}/telemetry", response_model=dict,
            summary="Live agent telemetry: role, task, model, credential, container, tokens, calls and blockers")
def agent_telemetry(agent_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    return agent_control.telemetry(db, agents.get(db, agent_id))


@router.post("/{agent_id}/pause", response_model=dict, summary="Stop offering new work to an agent")
def pause_agent(agent_id: str, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    return agent_control.pause(db, agents.get(db, agent_id), _actor(request))


@router.post("/{agent_id}/resume", response_model=dict,
             summary="Offer work to an agent again and release its kill switch")
def resume_agent(agent_id: str, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    return agent_control.resume(db, agents.get(db, agent_id), _actor(request))


@router.post("/{agent_id}/restart", response_model=dict,
             summary="Return live work to ready and mark the agent offline for a clean reconnect")
def restart_agent(agent_id: str, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    return agent_control.restart(db, agents.get(db, agent_id), _actor(request))


@router.post("/{agent_id}/reassign", response_model=dict,
             summary="Move a task from this agent to another agent of the same project")
def reassign_agent(agent_id: str, body: ReassignIn, request: Request,
                   db: Session = Depends(get_db)) -> dict[str, Any]:
    return agent_control.reassign(db, agents.get(db, agent_id), body.task_id, body.target_agent_id, _actor(request))


@router.post("/{agent_id}/context", response_model=dict, summary="Send an operator note to an agent inbox")
def agent_context(agent_id: str, body: ContextIn, request: Request,
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    return agent_control.send_context(db, agents.get(db, agent_id), body.note, body.task_id, _actor(request))


@router.post("/{agent_id}/stop", response_model=dict, summary="Stop an agent through the agent-scope kill switch")
def stop_agent(agent_id: str, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    return agent_control.stop(db, agents.get(db, agent_id), _actor(request))

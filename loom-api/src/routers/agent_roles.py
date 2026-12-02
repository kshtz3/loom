"""Read-only list of agent roles for the agent editor."""
from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from lib.db import get_db
from models.agent import AgentRole

router = APIRouter(prefix="/api/agent-roles", tags=["agents"])


@router.get("", response_model=list[dict], summary="List default roles and the roles of one project")
def list_roles(project_id: str | None = None, db: Session = Depends(get_db)) -> list[dict]:
    query = select(AgentRole).where(or_(AgentRole.project_id.is_(None), AgentRole.project_id == project_id))
    rows = db.scalars(query.order_by(AgentRole.name))
    return [{"id": r.id, "name": r.name, "description": r.description, "risk_ceiling": r.risk_ceiling,
             "allowed_tool_groups": r.allowed_tool_groups or [], "default_model_preset": r.default_model_preset,
             "project_id": r.project_id} for r in rows]

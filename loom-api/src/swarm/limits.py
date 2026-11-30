"""Pure and DB-backed spawn guard limit evaluation."""
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lib.exceptions import LoomError, ValidationFailed
from lib.timeutil import utcnow
from metering import cost
from models.agent import Agent
from models.usage import UsageLedger
from models.work import Mission

DEFAULT_MAX_CONCURRENT_AGENTS = 8
DEFAULT_MAX_DEPTH = 2
HARD_MAX_DEPTH = 4
DEFAULT_MAX_SPAWN_RATE = 10
DEFAULT_SPAWN_WINDOW_SECONDS = 60
MICRO_PER_USD = cost.MICRO * cost.CENTS_PER_UNIT


class SpawnLimitExceeded(LoomError):
    """A spawn guard limit was reached, so the sub-agent spawn is refused."""

    status_code = 429
    code = "spawn_limit_exceeded"


@dataclass(frozen=True)
class SpawnDecision:
    """Structured outcome of a spawn guard check."""

    allowed: bool
    exceeded_limit: str | None = None
    limit_value: float | int | None = None
    actual_value: float | int | None = None
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation of the decision."""
        return asdict(self)


def agent_depth(db: Session, agent: Agent) -> int:
    """Compute nesting depth of an agent (0 for root, 1 for direct child, etc.)."""
    depth = 0
    seen: set[str] = {agent.id}
    parent_id = agent.parent_agent_id
    while parent_id and parent_id not in seen:
        seen.add(parent_id)
        parent = db.get(Agent, parent_id)
        if parent is None:
            break
        depth += 1
        parent_id = parent.parent_agent_id
    return depth


def _count_concurrent_sub_agents(db: Session, project_id: str) -> int:
    stmt = select(func.count()).select_from(Agent).where(
        Agent.project_id == project_id,
        Agent.parent_agent_id.is_not(None),
        Agent.status != "stopped",
        Agent.state != "offline",
    )
    return int(db.scalar(stmt) or 0)


def _count_recent_spawns(db: Session, project_id: str, window_seconds: int, now: datetime) -> int:
    cutoff = now - timedelta(seconds=window_seconds)
    stmt = select(func.count()).select_from(Agent).where(
        Agent.project_id == project_id,
        Agent.parent_agent_id.is_not(None),
        Agent.created_at >= cutoff,
    )
    return int(db.scalar(stmt) or 0)


def _mission_spent_usd(db: Session, mission_id: str) -> float:
    stmt = select(func.coalesce(func.sum(UsageLedger.cost_microcents), 0)).where(
        UsageLedger.mission_id == mission_id
    )
    return int(db.scalar(stmt) or 0) / MICRO_PER_USD


def _deny(limit_name: str, limit_value: float | int, actual_value: float | int) -> SpawnDecision:
    return SpawnDecision(
        allowed=False,
        exceeded_limit=limit_name,
        limit_value=limit_value,
        actual_value=actual_value,
        reason=f"{limit_name}={limit_value} exceeded (actual={actual_value})",
    )


def _evaluate_limits(
    *,
    concurrent_agents: int,
    max_concurrent_agents: int,
    depth: int,
    max_depth: int,
    recent_spawns: int,
    max_spawn_rate: int,
    mission_spent_usd: float,
    estimated_cost_usd: float,
    mission_budget_usd: float | None,
) -> SpawnDecision:
    """Pure evaluation of the 4 spawn guard dimensions in deterministic order."""
    if max_depth < 1 or max_depth > HARD_MAX_DEPTH:
        raise ValidationFailed(
            f"max_depth must be between 1 and {HARD_MAX_DEPTH} (got {max_depth})",
            field="max_depth",
        )
    if concurrent_agents >= max_concurrent_agents:
        return _deny("max_concurrent_agents", max_concurrent_agents, concurrent_agents)
    if depth > max_depth:
        return _deny("max_depth", max_depth, depth)
    if recent_spawns >= max_spawn_rate:
        return _deny("max_spawn_rate", max_spawn_rate, recent_spawns)
    projected_usd = mission_spent_usd + estimated_cost_usd
    if mission_budget_usd is not None and projected_usd > mission_budget_usd:
        return _deny("mission_budget_usd", mission_budget_usd, round(projected_usd, 6))
    return SpawnDecision(allowed=True)


def check_spawn_allowed(
    db: Session | None = None,
    *,
    parent_agent: Agent | None = None,
    project_id: str | None = None,
    mission_id: str | None = None,
    concurrent_agents: int | None = None,
    max_concurrent_agents: int = DEFAULT_MAX_CONCURRENT_AGENTS,
    depth: int | None = None,
    max_depth: int = DEFAULT_MAX_DEPTH,
    recent_spawns: int | None = None,
    max_spawn_rate: int = DEFAULT_MAX_SPAWN_RATE,
    spawn_window_seconds: int = DEFAULT_SPAWN_WINDOW_SECONDS,
    mission_spent_usd: float | None = None,
    estimated_cost_usd: float = 0.0,
    mission_budget_usd: float | None = None,
    now: datetime | None = None,
    raise_on_exceed: bool = True,
) -> SpawnDecision:
    """Check all 4 spawn guard dimensions, reading missing values from DB when provided."""
    moment = now or utcnow()
    eff_project_id = project_id or (parent_agent.project_id if parent_agent else None)

    if concurrent_agents is None:
        concurrent_agents = _count_concurrent_sub_agents(db, eff_project_id) if db and eff_project_id else 0
    if depth is None:
        depth = agent_depth(db, parent_agent) + 1 if db and parent_agent else 1
    if recent_spawns is None:
        recent_spawns = (
            _count_recent_spawns(db, eff_project_id, spawn_window_seconds, moment)
            if db and eff_project_id
            else 0
        )
    if mission_spent_usd is None:
        mission_spent_usd = _mission_spent_usd(db, mission_id) if db and mission_id else 0.0
    if mission_budget_usd is None and db is not None and mission_id:
        mission = db.get(Mission, mission_id)
        if mission is not None:
            mission_budget_usd = mission.budget_limit_usd

    decision = _evaluate_limits(
        concurrent_agents=concurrent_agents,
        max_concurrent_agents=max_concurrent_agents,
        depth=depth,
        max_depth=max_depth,
        recent_spawns=recent_spawns,
        max_spawn_rate=max_spawn_rate,
        mission_spent_usd=mission_spent_usd,
        estimated_cost_usd=estimated_cost_usd,
        mission_budget_usd=mission_budget_usd,
    )
    if not decision.allowed and raise_on_exceed:
        raise SpawnLimitExceeded(decision.reason, field=decision.exceeded_limit)
    return decision

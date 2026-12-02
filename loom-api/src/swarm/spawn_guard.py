"""Shared spawn guard, sub-agent lifecycle, token revocation, and cost roll-up."""
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.exceptions import (
    AuthorizationError,
    NotFoundError,
    ScopeViolation,
    ValidationFailed,
)
from lib.leases import default_store
from lib.timeutil import new_id, utcnow
from metering import cost
from models.agent import Agent, AgentRole
from models.credential import CredentialPool
from models.usage import UsageLedger
from models.work import Task
from orchestrator import compiler
from rbac import session_tokens
from services import events
from swarm import attenuation
from swarm.limits import (
    DEFAULT_MAX_CONCURRENT_AGENTS,
    DEFAULT_MAX_DEPTH,
    DEFAULT_MAX_SPAWN_RATE,
    DEFAULT_SPAWN_WINDOW_SECONDS,
    HARD_MAX_DEPTH,
    MICRO_PER_USD,
    SpawnDecision,
    SpawnLimitExceeded,
    agent_depth,
    check_spawn_allowed,
)

AGENT_JTIS_PREFIX = "loom:agent:jtis:"

__all__ = [
    "AGENT_JTIS_PREFIX",
    "DEFAULT_MAX_CONCURRENT_AGENTS",
    "DEFAULT_MAX_DEPTH",
    "DEFAULT_MAX_SPAWN_RATE",
    "DEFAULT_SPAWN_WINDOW_SECONDS",
    "HARD_MAX_DEPTH",
    "MICRO_PER_USD",
    "SpawnDecision",
    "SpawnLimitExceeded",
    "SpawnResult",
    "agent_depth",
    "agent_jtis_key",
    "check_spawn_allowed",
    "roll_up_sub_agent_cost",
    "spawn_sub_agent",
    "stop_sub_agents",
]


@dataclass(frozen=True)
class SpawnResult:
    """Result of spawning a sub-agent, including its narrowed Session_Token and compiled rules."""

    agent: Agent
    token: str
    claims: session_tokens.SessionClaims
    decision: SpawnDecision
    compiled: compiler.CompiledAssignment | None = None


def agent_jtis_key(agent_id: str) -> str:
    """Valkey set key tracking issued Session_Token JTIs for one agent."""
    return f"{AGENT_JTIS_PREFIX}{agent_id}"


def _valkey(client: redis.Redis | None) -> redis.Redis:
    return client if client is not None else default_store().client


def _track_agent_jti(client: redis.Redis, agent_id: str, jti: str, ttl_seconds: int) -> None:
    key = agent_jtis_key(agent_id)
    pipe = client.pipeline(transaction=True)
    pipe.sadd(key, jti)
    pipe.expire(key, max(1, ttl_seconds + session_tokens.ATTEMPT_TRACKING_GRACE_SECONDS))
    pipe.execute()


def _descendant_ids(db: Session, parent_agent_id: str) -> list[str]:
    """Return all descendant agent IDs under parent_agent_id in BFS order."""
    visited: set[str] = {parent_agent_id}
    descendants: list[str] = []
    queue: deque[str] = deque([parent_agent_id])
    while queue:
        current = queue.popleft()
        children = db.scalars(select(Agent.id).where(Agent.parent_agent_id == current)).all()
        for child_id in children:
            if child_id not in visited:
                visited.add(child_id)
                descendants.append(child_id)
                queue.append(child_id)
    return descendants


def _validate_pool_for_project(db: Session, credential_pool_id: str | None, project_id: str) -> str | None:
    if credential_pool_id is None:
        return None
    pool = db.get(CredentialPool, credential_pool_id)
    if pool is None:
        raise NotFoundError(f"credential pool {credential_pool_id} not found")
    if pool.project_id != project_id:
        raise ScopeViolation(
            f"credential pool {credential_pool_id} does not belong to project {project_id}",
            field="credential_pool_id",
        )
    return pool.id


def _validate_role(
    db: Session, role_id: str | None, project_id: str, requested_tool_groups: list[str]
) -> AgentRole | None:
    if role_id is None:
        return None
    role = db.get(AgentRole, role_id)
    if role is None:
        raise NotFoundError(f"agent role {role_id} not found")
    if role.project_id is not None and role.project_id != project_id:
        raise ScopeViolation(
            f"agent role {role_id} does not belong to project {project_id}",
            field="role_id",
        )
    if role.allowed_tool_groups:
        allowed = set(role.allowed_tool_groups)
        extra = [group for group in requested_tool_groups if group not in allowed]
        if extra:
            raise AuthorizationError(
                f"requested tool_groups exceed role scope: {', '.join(extra)}",
                field="requested_tool_groups",
            )
    return role


def _resolve_task(db: Session, task_id: str | None, project_id: str) -> Task | None:
    if task_id is None:
        return None
    task = db.get(Task, task_id)
    if task is None:
        raise NotFoundError(f"task {task_id} not found")
    if task.project_id != project_id:
        raise ScopeViolation(f"task {task_id} does not belong to project {project_id}", field="task_id")
    return task


def _issue_child_token(
    conn: redis.Redis,
    *,
    parent_token: str,
    sub_agent_id: str,
    project_id: str,
    requested_tool_groups: list[str],
    ttl_seconds: int | None,
    moment: datetime,
) -> tuple[str, session_tokens.SessionClaims]:
    token = session_tokens.issue_sub_agent_token(
        parent_token,
        sub_agent_id=sub_agent_id,
        tool_groups=requested_tool_groups,
        ttl_seconds=ttl_seconds,
        now=moment,
        client=conn,
    )
    claims = session_tokens.verify_session_token(token, now=moment, client=conn)
    ttl_left = max(1, claims.exp - int(moment.timestamp()))
    if claims.project_id != project_id:
        session_tokens.revoke_jti(claims.jti, ttl_left, client=conn)
        raise ScopeViolation("parent_token project_id does not match parent_agent", field="parent_token")
    _track_agent_jti(conn, sub_agent_id, claims.jti, ttl_left)
    return token, claims


def _persist_child_agent(
    db: Session,
    *,
    sub_agent_id: str,
    parent_agent: Agent,
    project_id: str,
    role_id: str | None,
    task_id: str | None,
    effective_pool_id: str | None,
    claims: session_tokens.SessionClaims,
    display_name: str | None,
    runtime: str,
    model: str,
    moment: datetime,
    policy_hash: str = "",
    role_name: str = "",
    skill_ids: list[str] | None = None,
) -> Agent:
    child = Agent(
        id=sub_agent_id,
        display_name=display_name or f"sub-{sub_agent_id}",
        runtime=runtime,
        model=model or parent_agent.model,
        capabilities=list(claims.tool_groups),
        home_project_id=parent_agent.home_project_id or project_id,
        project_id=project_id,
        parent_agent_id=parent_agent.id,
        role_id=role_id,
        status="running",
        credential_pool_id=effective_pool_id,
        accepting_work=False,
        state="connected",
        state_reason=f"spawned by {parent_agent.id}",
        created_at=moment,
    )
    db.add(child)
    event_data: dict[str, Any] = {
        "agent_id": child.id,
        "parent_agent_id": parent_agent.id,
        "task_id": task_id,
    }
    if policy_hash:
        event_data["policy_hash"] = policy_hash
    if role_name:
        event_data["role"] = role_name
    if skill_ids:
        event_data["skill_ids"] = skill_ids
    events.record(
        db,
        "swarm.sub_agent_spawned",
        f"{child.display_name} spawned by {parent_agent.id}",
        actor=parent_agent.id,
        project_id=project_id,
        data=event_data,
    )
    db.commit()
    db.refresh(child)
    return child


def _check_child_budget(db: Session, parent_agent: Agent) -> None:
    """Refuse a spawn once the parent has reached its own direct-child limit."""
    limit = parent_agent.max_children
    if limit is None:
        return
    children = len(db.scalars(select(Agent.id).where(Agent.parent_agent_id == parent_agent.id)).all())
    if children >= limit:
        raise SpawnLimitExceeded(f"agent {parent_agent.id} reached its limit of {limit} sub-agents",
                                 field="max_children")


def spawn_sub_agent(
    db: Session,
    *,
    parent_agent: Agent,
    parent_token: str,
    role_id: str | None,
    task_id: str | None,
    requested_tool_groups: list[str],
    credential_pool_id: str | None,
    display_name: str | None = None,
    runtime: str = "loom_agent",
    model: str = "",
    ttl_seconds: int | None = None,
    max_concurrent_agents: int = DEFAULT_MAX_CONCURRENT_AGENTS,
    max_depth: int = DEFAULT_MAX_DEPTH,
    max_spawn_rate: int = DEFAULT_MAX_SPAWN_RATE,
    estimated_cost_usd: float = 0.0,
    now: datetime | None = None,
    valkey_client: redis.Redis | None = None,
    parent_permissions: compiler.PermissionSet | None = None,
    writable_globs: Sequence[str] | None = None,
    max_turns: int | None = None,
    max_usd: float | None = None,
    parent_max_turns: int | None = None,
    parent_max_usd: float | None = None,
) -> SpawnResult:
    """Validate spawn limits, enforce downward attenuation, compile 5-tier rules, and create child Agent."""
    if not parent_agent.project_id:
        raise ValidationFailed("parent_agent must belong to a project", field="project_id")
    project_id = parent_agent.project_id
    moment = now or utcnow()
    conn = _valkey(valkey_client)

    parent_task = _resolve_task(db, task_id, project_id)
    mission_id = parent_task.mission_id if parent_task is not None else None
    role_row = _validate_role(db, role_id, project_id, requested_tool_groups)
    effective_pool_id = _validate_pool_for_project(
        db, credential_pool_id or parent_agent.credential_pool_id, project_id
    )
    decision = check_spawn_allowed(
        db, parent_agent=parent_agent, project_id=project_id, mission_id=mission_id,
        max_concurrent_agents=max_concurrent_agents, max_depth=max_depth, max_spawn_rate=max_spawn_rate,
        estimated_cost_usd=estimated_cost_usd, now=moment, raise_on_exceed=True,
    )
    _check_child_budget(db, parent_agent)
    parent_claims = session_tokens.verify_session_token(parent_token, now=moment, client=conn)
    sub_role = role_row.name if role_row is not None else (role_id or "backend_engineer")
    parent_perms = attenuation.resolve_parent_permissions(
        db, parent_agent=parent_agent, parent_claims=parent_claims, mission_id=mission_id,
        max_depth=max_depth, parent_permissions=parent_permissions,
        parent_max_turns=parent_max_turns, parent_max_usd=parent_max_usd,
    )
    child_perms = attenuation.build_child_permissions(
        parent_perms=parent_perms, sub_role=sub_role, requested_tool_groups=requested_tool_groups,
        writable_globs=writable_globs, max_turns=max_turns, max_usd=max_usd,
    )
    compiler.attenuate_permissions(parent_perms, child_perms, strict=True)

    sub_agent_id = new_id("ag")
    compiled, skills, skill_decision = attenuation.compile_sub_agent_assignment(
        db, project_id=project_id, sub_agent_id=sub_agent_id, sub_role=sub_role,
        display_name=display_name, parent_task=parent_task,
        parent_perms=parent_perms, child_perms=child_perms,
    )
    token, claims = _issue_child_token(
        conn, parent_token=parent_token, sub_agent_id=sub_agent_id, project_id=project_id,
        requested_tool_groups=requested_tool_groups, ttl_seconds=ttl_seconds, moment=moment,
    )
    child = _persist_child_agent(
        db, sub_agent_id=sub_agent_id, parent_agent=parent_agent, project_id=project_id,
        role_id=role_id, task_id=task_id, effective_pool_id=effective_pool_id, claims=claims,
        display_name=display_name, runtime=runtime, model=model, moment=moment,
        policy_hash=compiled.policy_hash, role_name=sub_role,
        skill_ids=[str(item["skill_id"]) for item in skills if item.get("skill_id")],
    )
    compiler.record_skill_activations(
        db, attempt_id=parent_claims.attempt_id, agent_id=child.id, decision=skill_decision
    )
    return SpawnResult(agent=child, token=token, claims=claims, decision=decision, compiled=compiled)


def _revoke_agent_jtis(conn: redis.Redis, agent_id: str, ttl_seconds: int = 3600) -> int:
    key = agent_jtis_key(agent_id)
    raw_jtis = conn.smembers(key)
    if not raw_jtis:
        return 0
    revoked = 0
    for raw in raw_jtis:
        jti = raw.decode() if isinstance(raw, bytes) else str(raw)
        if jti:
            session_tokens.revoke_jti(jti, ttl_seconds, client=conn)
            revoked += 1
    conn.delete(key)
    return revoked


def stop_sub_agents(
    db: Session,
    *,
    parent_agent_id: str,
    attempt_id: str | None = None,
    valkey_client: redis.Redis | None = None,
) -> dict[str, Any]:
    """Mark active descendant sub-agents stopped/offline and revoke their Session_Tokens."""
    descendant_ids = _descendant_ids(db, parent_agent_id)
    conn = _valkey(valkey_client)
    stopped_ids: list[str] = []
    revoked_tokens = 0
    project_id: str | None = None

    for agent_id in descendant_ids:
        agent = db.get(Agent, agent_id)
        if agent is None:
            continue
        project_id = project_id or agent.project_id
        if agent.status != "stopped" or agent.state != "offline":
            agent.status = "stopped"
            agent.state = "offline"
            agent.state_reason = f"stopped by cascade from {parent_agent_id}"
            agent.accepting_work = False
            stopped_ids.append(agent_id)
        revoked_tokens += _revoke_agent_jtis(conn, agent_id)

    if attempt_id:
        revoked_tokens += session_tokens.revoke_attempt(attempt_id, client=conn)

    if stopped_ids:
        events.record(
            db,
            "swarm.sub_agents_stopped",
            f"stopped {len(stopped_ids)} sub-agent(s) under {parent_agent_id}",
            actor=parent_agent_id,
            project_id=project_id,
            data={"parent_agent_id": parent_agent_id, "stopped_agent_ids": stopped_ids},
        )
    db.commit()
    return {
        "parent_agent_id": parent_agent_id,
        "stopped_agent_ids": stopped_ids,
        "revoked_tokens": revoked_tokens,
    }


def _add_bucket(buckets: dict[str, dict[str, Any]], key: str | None, in_tok: int, out_tok: int, micro: int) -> None:
    if not key:
        return
    bucket = buckets.setdefault(key, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_microcents": 0})
    bucket["calls"] += 1
    bucket["input_tokens"] += in_tok
    bucket["output_tokens"] += out_tok
    bucket["cost_microcents"] += micro


def roll_up_sub_agent_cost(db: Session, *, parent_agent_id: str) -> dict[str, Any]:
    """Aggregate tokens and cost across parent, descendants, and their Missions."""
    descendant_ids = _descendant_ids(db, parent_agent_id)
    all_ids = [parent_agent_id, *descendant_ids]
    rows = db.scalars(
        select(UsageLedger).where(
            UsageLedger.agent_id.in_(all_ids)
            | UsageLedger.agent_lineage.contains(f",{parent_agent_id},", autoescape=True)
        )
    ).all()

    by_agent: dict[str, dict[str, Any]] = {}
    by_mission: dict[str, dict[str, Any]] = {}
    total_in, total_out, total_micro = 0, 0, 0

    for row in rows:
        in_tok, out_tok, micro = int(row.input_tokens or 0), int(row.output_tokens or 0), int(row.cost_microcents or 0)
        total_in += in_tok
        total_out += out_tok
        total_micro += micro
        _add_bucket(by_agent, row.agent_id, in_tok, out_tok, micro)
        _add_bucket(by_mission, row.mission_id, in_tok, out_tok, micro)

    for bucket in (*by_agent.values(), *by_mission.values()):
        bucket["total_tokens"] = bucket["input_tokens"] + bucket["output_tokens"]
        bucket["cost_cents"] = cost.to_cents(bucket["cost_microcents"])
        bucket["cost_usd"] = bucket["cost_microcents"] / MICRO_PER_USD

    return {
        "parent_agent_id": parent_agent_id,
        "descendant_agent_ids": descendant_ids,
        "calls": len(rows),
        "input_tokens": total_in,
        "output_tokens": total_out,
        "total_tokens": total_in + total_out,
        "cost_microcents": total_micro,
        "cost_cents": cost.to_cents(total_micro),
        "cost_usd": total_micro / MICRO_PER_USD,
        "by_agent": by_agent,
        "by_mission": by_mission,
    }

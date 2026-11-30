"""Dynamic swarm sizing from task graph, capacity, credential headroom, and budget."""
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lib.timeutil import new_id
from models.agent import Agent
from models.work import Mission, PlanVersion, Task
from services import tasks as task_service
from swarm.limits import DEFAULT_MAX_CONCURRENT_AGENTS, MICRO_PER_USD
from models.usage import UsageLedger

DEFAULT_AGENT_COST_USD = 0.5


@dataclass(frozen=True)
class SwarmSizingInputs:
    """Normalized inputs for `compute_swarm_plan`."""

    complexity: str = "medium"
    affected_modules: int = 1
    total_tasks: int = 0
    ready_parallel_tasks: int = 0
    blocked_or_dependent_tasks: int = 0
    credential_headroom: int = DEFAULT_MAX_CONCURRENT_AGENTS
    container_capacity: int = DEFAULT_MAX_CONCURRENT_AGENTS
    budget_remaining_usd: float | None = None
    estimated_cost_per_agent_usd: float = DEFAULT_AGENT_COST_USD
    current_agents: int = 0
    max_concurrent_agents: int = DEFAULT_MAX_CONCURRENT_AGENTS


@dataclass(frozen=True)
class RoleAllocation:
    """Specialist role allocation chosen by the orchestrator within swarm budget/concurrency caps."""

    role: str
    count: int
    model_preset: str
    skills: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SwarmPlan:
    """Computed swarm target size, delta action, limiting factor, and rationale."""

    target_agents: int
    current_agents: int
    delta: int
    action: str
    limiting_factor: str
    work_demand: int
    rationale: str
    role_allocations: list[dict[str, Any]] = ()  # type: ignore[assignment]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation of the swarm plan."""
        return asdict(self)


def _work_demand(inputs: SwarmSizingInputs) -> int:
    if inputs.total_tasks <= 0 or inputs.ready_parallel_tasks <= 0:
        return 0
    base = min(inputs.ready_parallel_tasks, max(1, inputs.affected_modules, inputs.ready_parallel_tasks))
    comp = (inputs.complexity or "medium").lower()
    if comp == "low":
        return min(base, 2)
    if comp == "high":
        return min(inputs.ready_parallel_tasks + 1, max(2, base + 1))
    return base


def compute_swarm_plan(inputs: SwarmSizingInputs) -> SwarmPlan:
    """Compute target swarm size and grow/shrink/hold action with explicit rationale."""
    demand = _work_demand(inputs)
    if demand == 0:
        action = "shrink" if inputs.current_agents > 0 else "hold"
        rationale = (
            f"action={action}; target=0 (current={inputs.current_agents}); "
            f"total_tasks={inputs.total_tasks}, ready_parallel={inputs.ready_parallel_tasks}; "
            "no parallelizable work ready"
        )
        return SwarmPlan(
            target_agents=0,
            current_agents=inputs.current_agents,
            delta=-inputs.current_agents,
            action=action,
            limiting_factor="parallelizable_work",
            work_demand=0,
            rationale=rationale,
        )

    budget_cap = inputs.max_concurrent_agents
    if inputs.budget_remaining_usd is not None:
        per_agent = max(0.01, inputs.estimated_cost_per_agent_usd)
        budget_cap = max(0, int(inputs.budget_remaining_usd // per_agent))

    caps: list[tuple[str, int]] = [
        ("parallelizable_work", demand),
        ("container_capacity", max(0, inputs.container_capacity)),
        ("credential_headroom", max(0, inputs.credential_headroom)),
        ("budget", max(0, budget_cap)),
        ("max_concurrent_agents", max(0, inputs.max_concurrent_agents)),
    ]
    limiting_factor, target = min(caps, key=lambda item: item[1])
    delta = target - inputs.current_agents
    action = "grow" if delta > 0 else ("shrink" if delta < 0 else "hold")
    rationale = (
        f"action={action}; target={target} (current={inputs.current_agents}, delta={delta:+d}); "
        f"demand={demand} (complexity={inputs.complexity}, modules={inputs.affected_modules}, "
        f"ready={inputs.ready_parallel_tasks}/{inputs.total_tasks}); "
        f"limiting_factor={limiting_factor}"
    )
    return SwarmPlan(
        target_agents=target,
        current_agents=inputs.current_agents,
        delta=delta,
        action=action,
        limiting_factor=limiting_factor,
        work_demand=demand,
        rationale=rationale,
    )


def allocate_specialist_roles(
    target_agents: int,
    active_tasks: list[Task],
) -> list[dict[str, Any]]:
    """Allocate specialist IDE roles within `target_agents` (no new sizing algorithm)."""
    if target_agents <= 0:
        return []
    component_roles = {
        "ui": ("frontend-engineer", "balanced", ["code-review", "tdd-loop"]),
        "frontend": ("frontend-engineer", "balanced", ["code-review", "tdd-loop"]),
        "db": ("database-engineer", "balanced", ["migration-safety"]),
        "security": ("security-reviewer", "reasoning", ["security-review"]),
        "test": ("test-engineer", "fast", ["tdd-loop"]),
        "docs": ("documentation-writer", "fast", ["code-review"]),
    }
    counts: dict[str, tuple[int, str, list[str]]] = {}
    remaining = target_agents
    for task in active_tasks:
        if remaining <= 0:
            break
        comp = (task.component or "").lower()
        role, preset, skills = component_roles.get(comp, ("backend-engineer", "balanced", ["code-review", "tdd-loop"]))
        prev_count, _, _ = counts.get(role, (0, preset, skills))
        counts[role] = (prev_count + 1, preset, skills)
        remaining -= 1
    if not counts:
        counts["project-manager"] = (1, "balanced", ["code-review"])
    return [
        RoleAllocation(role=role, count=cnt, model_preset=preset, skills=sk).to_dict()
        for role, (cnt, preset, sk) in counts.items()
    ]


def _mission_spent_usd(db: Session, mission_id: str) -> float:
    stmt = select(func.coalesce(func.sum(UsageLedger.cost_microcents), 0)).where(
        UsageLedger.mission_id == mission_id
    )
    return float(db.scalar(stmt) or 0) / MICRO_PER_USD


def plan_and_record_swarm(
    db: Session,
    *,
    mission_id: str,
    complexity: str = "medium",
    credential_headroom: int = DEFAULT_MAX_CONCURRENT_AGENTS,
    container_capacity: int = DEFAULT_MAX_CONCURRENT_AGENTS,
    max_concurrent_agents: int = DEFAULT_MAX_CONCURRENT_AGENTS,
) -> SwarmPlan:
    """Inspect a Mission's live Task graph, compute swarm sizing, and record rationale on PlanVersion."""
    mission = db.get(Mission, mission_id)
    if mission is None:
        raise ValueError(f"mission {mission_id} not found")

    all_tasks = list(db.scalars(select(Task).where(Task.mission_id == mission_id)).all())
    active_tasks = [t for t in all_tasks if t.status not in ("done", "cancelled", "failed")]
    ready_parallel = [t for t in active_tasks if t.status == "ready" and task_service.deps_done(db, t)]
    modules = {t.component for t in active_tasks if t.component}
    current_agents = int(
        db.scalar(
            select(func.count()).select_from(Agent).where(
                Agent.project_id == mission.project_id,
                Agent.parent_agent_id.is_not(None),
                Agent.status != "stopped",
                Agent.state != "offline",
            )
        )
        or 0
    )

    budget_remaining: float | None = None
    if mission.budget_limit_usd is not None:
        budget_remaining = max(0.0, float(mission.budget_limit_usd) - _mission_spent_usd(db, mission_id))

    inputs = SwarmSizingInputs(
        complexity=complexity,
        affected_modules=max(1, len(modules)),
        total_tasks=len(active_tasks),
        ready_parallel_tasks=len(ready_parallel),
        blocked_or_dependent_tasks=max(0, len(active_tasks) - len(ready_parallel)),
        credential_headroom=credential_headroom,
        container_capacity=container_capacity,
        budget_remaining_usd=budget_remaining,
        current_agents=current_agents,
        max_concurrent_agents=max_concurrent_agents,
    )
    plan = compute_swarm_plan(inputs)
    allocations = allocate_specialist_roles(plan.target_agents, active_tasks)
    plan_payload = {**plan.to_dict(), "role_allocations": allocations}

    latest = db.scalar(
        select(PlanVersion)
        .where(PlanVersion.mission_id == mission_id)
        .order_by(PlanVersion.version.desc())
        .limit(1)
    )
    if latest is not None:
        latest.rationale = plan.rationale
        latest.plan_json = {**(latest.plan_json or {}), "swarm_plan": plan_payload, "role_allocations": allocations}
    else:
        db.add(
            PlanVersion(
                id=new_id("pv"),
                mission_id=mission_id,
                project_id=mission.project_id,
                version=1,
                inputs_summary=f"tasks={len(active_tasks)}, ready={len(ready_parallel)}",
                plan_json={"swarm_plan": plan_payload, "role_allocations": allocations},
                rationale=plan.rationale,
            )
        )
    db.commit()
    return plan

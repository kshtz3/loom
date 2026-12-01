"""Per-workspace resource/budget throttling and live Swarm topology graph builder."""
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lib.exceptions import NotFoundError
from models.agent import Agent
from models.project import Project
from models.run import Run
from models.system import Setting
from models.usage import UsageLedger
from models.work import Mission, Task
from models.worktree import Worktree
from services import events

THROTTLE_SETTING_KEY = "workspace_throttles"
ACTIVE_RUN_STATUSES = ("queued", "claimed", "running")


class WorkspaceThrottleCap(BaseModel):
    """Resource and token budget cap for a single workspace/project."""

    project_id: str
    max_containers: int = Field(default=4, ge=0, le=64)
    max_cpu_cores: float = Field(default=8.0, ge=0.0, le=256.0)
    max_memory_mb: int = Field(default=8192, ge=0, le=1048576)
    max_daily_tokens: int = Field(default=2_000_000, ge=0)
    paused: bool = False


class WorkspaceThrottleIn(BaseModel):
    """Request body for updating a workspace's throttle caps or pause state."""

    project_id: str
    max_containers: int | None = Field(default=None, ge=0, le=64)
    max_cpu_cores: float | None = Field(default=None, ge=0.0, le=256.0)
    max_memory_mb: int | None = Field(default=None, ge=0, le=1048576)
    max_daily_tokens: int | None = Field(default=None, ge=0)
    paused: bool | None = None


class QuotaCheckOut(BaseModel):
    """Result of checking a workspace resource/budget quota."""

    allowed: bool
    project_id: str
    reason: str = ""
    cap: WorkspaceThrottleCap
    usage: dict[str, float | int]


class TopologyNode(BaseModel):
    """Single node in the live Swarm topology graph."""

    id: str
    kind: str
    label: str
    status: str
    project_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class TopologyEdge(BaseModel):
    """Directed edge in the live Swarm topology graph."""

    source: str
    target: str
    relation: str


class WorkspaceQuotaSummary(BaseModel):
    """Per-workspace cap and live usage summary for the Swarm map."""

    project_id: str
    name: str
    cap: WorkspaceThrottleCap
    usage: dict[str, float | int]
    quota_allowed: bool
    active_missions: int
    active_tasks: int
    active_worktrees: int
    active_containers: int


class SwarmTopologyOut(BaseModel):
    """Live Swarm topology graph linking Mission -> Tasks -> Agents -> Worktrees -> Containers."""

    nodes: list[TopologyNode]
    edges: list[TopologyEdge]
    workspaces: list[WorkspaceQuotaSummary]
    counts: dict[str, int]


def _load_throttle_map(db: Session) -> dict[str, dict[str, Any]]:
    row = db.get(Setting, THROTTLE_SETTING_KEY)
    if row is None or not isinstance(row.value, dict):
        return {}
    return dict(row.value)


def get_workspace_cap(db: Session, project_id: str) -> WorkspaceThrottleCap:
    """Return the configured throttle cap for `project_id`, or defaults if unset."""
    raw = _load_throttle_map(db).get(project_id)
    if isinstance(raw, dict):
        return WorkspaceThrottleCap(project_id=project_id, **{k: v for k, v in raw.items() if k != "project_id"})
    return WorkspaceThrottleCap(project_id=project_id)


def list_workspace_caps(db: Session) -> dict[str, WorkspaceThrottleCap]:
    """Return all explicitly configured workspace throttle caps keyed by project_id."""
    stored = _load_throttle_map(db)
    return {
        pid: WorkspaceThrottleCap(project_id=pid, **{k: v for k, v in data.items() if k != "project_id"})
        for pid, data in stored.items()
        if isinstance(data, dict)
    }


def set_workspace_cap(
    db: Session,
    patch: WorkspaceThrottleIn,
    *,
    actor: str = "operator",
) -> WorkspaceThrottleCap:
    """Persist updated throttle caps or pause state for a workspace."""
    if db.get(Project, patch.project_id) is None:
        raise NotFoundError(f"project {patch.project_id} not found")
    current = get_workspace_cap(db, patch.project_id)
    updates = patch.model_dump(exclude_none=True, exclude={"project_id"})
    updated = current.model_copy(update=updates)

    store = _load_throttle_map(db)
    store[patch.project_id] = updated.model_dump()
    row = db.get(Setting, THROTTLE_SETTING_KEY)
    if row is None:
        db.add(Setting(key=THROTTLE_SETTING_KEY, value=store))
    else:
        row.value = store
    events.record(
        db,
        "workspace.throttled",
        f"Workspace {patch.project_id} throttle updated",
        actor=actor,
        project_id=patch.project_id,
        data=updated.model_dump(),
    )
    db.commit()
    return updated


def _daily_tokens_used(db: Session, project_id: str) -> int:
    day_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    total = db.scalar(
        select(func.coalesce(func.sum(UsageLedger.input_tokens + UsageLedger.output_tokens), 0)).where(
            UsageLedger.project_id == project_id,
            UsageLedger.created_at >= day_start,
        )
    )
    return int(total or 0)


def _active_run_count(db: Session, project_id: str) -> int:
    count = db.scalar(
        select(func.count(Run.id)).where(
            Run.project_id == project_id,
            Run.status.in_(ACTIVE_RUN_STATUSES),
        )
    )
    return int(count or 0)


def check_workspace_quota(
    db: Session,
    project_id: str,
    *,
    requested_containers: int = 1,
    requested_cpu_cores: float = 0.0,
    requested_memory_mb: int = 0,
    active_containers: int | None = None,
    active_cpu_cores: float | None = None,
    active_memory_mb: int | None = None,
    daily_tokens: int | None = None,
) -> QuotaCheckOut:
    """Check whether a workspace can launch additional work under its resource and token caps."""
    cap = get_workspace_cap(db, project_id)
    cur_containers = _active_run_count(db, project_id) if active_containers is None else active_containers
    cur_cpu = float(cur_containers) if active_cpu_cores is None else active_cpu_cores
    cur_mem = 0 if active_memory_mb is None else active_memory_mb
    cur_tokens = _daily_tokens_used(db, project_id) if daily_tokens is None else daily_tokens
    usage: dict[str, float | int] = {
        "containers": cur_containers,
        "cpu_cores": cur_cpu,
        "memory_mb": cur_mem,
        "daily_tokens": cur_tokens,
    }
    reason = _quota_violation(
        cap,
        cur_containers + requested_containers,
        cur_cpu + requested_cpu_cores,
        cur_mem + requested_memory_mb,
        cur_tokens,
    )
    return QuotaCheckOut(allowed=reason == "", project_id=project_id, reason=reason, cap=cap, usage=usage)


def _quota_violation(
    cap: WorkspaceThrottleCap,
    next_containers: int,
    next_cpu: float,
    next_memory_mb: int,
    daily_tokens: int,
) -> str:
    if cap.paused:
        return "workspace is paused"
    if next_containers > cap.max_containers:
        return f"container cap exceeded ({next_containers} > {cap.max_containers})"
    if next_cpu > cap.max_cpu_cores:
        return f"cpu cap exceeded ({next_cpu} > {cap.max_cpu_cores})"
    if next_memory_mb > cap.max_memory_mb:
        return f"memory cap exceeded ({next_memory_mb} > {cap.max_memory_mb})"
    if daily_tokens >= cap.max_daily_tokens:
        return f"daily token cap exceeded ({daily_tokens} >= {cap.max_daily_tokens})"
    return ""


def _filtered_projects(
    db: Session,
    project_id: str | None,
    allowed_projects: set[str] | None,
) -> list[Project]:
    query = select(Project).where(Project.archived_at.is_(None), Project.deleted_at.is_(None)).order_by(Project.name)
    if project_id is not None:
        query = query.where(Project.id == project_id)
    if allowed_projects is not None:
        query = query.where(Project.id.in_(allowed_projects))
    return list(db.scalars(query))


def _append_task_links(
    task: Task,
    edges: list[TopologyEdge],
    seen_agents: set[str],
) -> None:
    parent = f"mission:{task.mission_id}" if task.mission_id else f"project:{task.project_id}"
    rel = "has_task"
    edges.append(TopologyEdge(source=parent, target=f"task:{task.id}", relation=rel))
    if task.assigned_agent_id:
        edges.append(TopologyEdge(source=f"task:{task.id}", target=f"agent:{task.assigned_agent_id}", relation="assigned_to"))
        seen_agents.add(task.assigned_agent_id)


def _append_containers(
    containers: list[dict[str, Any]],
    project_ids: set[str],
    nodes: list[TopologyNode],
    edges: list[TopologyEdge],
) -> dict[str, int]:
    counts_by_project: dict[str, int] = {}
    for ctr in containers:
        pid = ctr.get("project_id")
        if pid not in project_ids:
            continue
        cid = str(ctr.get("id") or ctr.get("name") or "")
        if not cid:
            continue
        counts_by_project[pid] = counts_by_project.get(pid, 0) + 1
        nodes.append(
            TopologyNode(
                id=f"container:{cid}",
                kind="container",
                label=str(ctr.get("name") or cid[:12]),
                status=str(ctr.get("status") or "unknown"),
                project_id=pid,
                metadata={"limits": ctr.get("limits") or {}},
            )
        )
        task_id = ctr.get("task_id")
        if task_id:
            edges.append(TopologyEdge(source=f"task:{task_id}", target=f"container:{cid}", relation="runs_in"))
    return counts_by_project


def build_swarm_topology(
    db: Session,
    *,
    project_id: str | None = None,
    allowed_projects: set[str] | None = None,
    containers: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the live Swarm topology graph linking Mission -> Tasks -> Agents -> Worktrees -> Containers."""
    proj_rows = _filtered_projects(db, project_id, allowed_projects)
    pids = {p.id for p in proj_rows}
    nodes: list[TopologyNode] = [
        TopologyNode(id=f"project:{p.id}", kind="project", label=p.name, status=p.status, project_id=p.id)
        for p in proj_rows
    ]
    edges: list[TopologyEdge] = []

    missions = list(db.scalars(select(Mission).where(Mission.project_id.in_(pids)))) if pids else []
    for m in missions:
        nodes.append(TopologyNode(id=f"mission:{m.id}", kind="mission", label=m.goal[:80], status=m.status, project_id=m.project_id))
        edges.append(TopologyEdge(source=f"project:{m.project_id}", target=f"mission:{m.id}", relation="has_mission"))

    tasks = list(db.scalars(select(Task).where(Task.project_id.in_(pids)))) if pids else []
    seen_agents: set[str] = set()
    for t in tasks:
        nodes.append(TopologyNode(id=f"task:{t.id}", kind="task", label=t.title, status=t.status, project_id=t.project_id))
        _append_task_links(t, edges, seen_agents)

    worktrees = list(db.scalars(select(Worktree).where(Worktree.project_id.in_(pids), Worktree.status != "removed"))) if pids else []
    for wt in worktrees:
        nodes.append(TopologyNode(id=f"worktree:{wt.id}", kind="worktree", label=wt.branch, status=wt.status, project_id=wt.project_id))
        edges.append(TopologyEdge(source=f"task:{wt.task_id}", target=f"worktree:{wt.id}", relation="uses_worktree"))
        if wt.agent_id:
            seen_agents.add(wt.agent_id)

    agents = list(db.scalars(select(Agent).where(Agent.id.in_(seen_agents) | Agent.project_id.in_(pids)))) if pids else []
    for ag in agents:
        nodes.append(TopologyNode(id=f"agent:{ag.id}", kind="agent", label=ag.display_name, status=ag.state, project_id=ag.project_id))

    ctr_counts = _append_containers(containers or [], pids, nodes, edges)
    workspaces = _build_workspace_summaries(db, proj_rows, missions, tasks, worktrees, ctr_counts)
    return SwarmTopologyOut(
        nodes=nodes,
        edges=edges,
        workspaces=workspaces,
        counts={
            "projects": len(proj_rows),
            "missions": len(missions),
            "tasks": len(tasks),
            "agents": len(agents),
            "worktrees": len(worktrees),
            "containers": sum(ctr_counts.values()),
            "edges": len(edges),
        },
    ).model_dump()


def _build_workspace_summaries(
    db: Session,
    proj_rows: list[Project],
    missions: list[Mission],
    tasks: list[Task],
    worktrees: list[Worktree],
    ctr_counts: dict[str, int],
) -> list[WorkspaceQuotaSummary]:
    summaries: list[WorkspaceQuotaSummary] = []
    for p in proj_rows:
        active_ctr = ctr_counts.get(p.id, 0) or None
        quota = check_workspace_quota(db, p.id, requested_containers=0, active_containers=active_ctr)
        summaries.append(
            WorkspaceQuotaSummary(
                project_id=p.id,
                name=p.name,
                cap=quota.cap,
                usage=quota.usage,
                quota_allowed=quota.allowed,
                active_missions=sum(1 for m in missions if m.project_id == p.id and m.status not in ("completed", "cancelled", "failed")),
                active_tasks=sum(1 for t in tasks if t.project_id == p.id and t.status in ("claimed", "running", "verifying")),
                active_worktrees=sum(1 for w in worktrees if w.project_id == p.id),
                active_containers=int(quota.usage["containers"]),
            )
        )
    return summaries

"""Sub-agent permission attenuation and 5-tier assignment compilation helpers."""
from collections.abc import Sequence
from typing import Any

from sqlalchemy.orm import Session

from models.agent import Agent, AgentRole
from models.project import Project
from models.work import Mission, Task
from orchestrator import compiler
from rbac import session_tokens
from registry.specialist_roles import get_sdlc_role
from swarm.limits import _mission_spent_usd, agent_depth

DEFAULT_SUBAGENT_MAX_TURNS = 20


def effective_parent_usd(
    db: Session, mission_id: str | None, parent_max_usd: float | None
) -> float | None:
    """Compute remaining USD ceiling from Mission budget and optional explicit parent cap."""
    remaining: float | None = None
    if mission_id:
        mission = db.get(Mission, mission_id)
        if mission is not None and mission.budget_limit_usd is not None:
            remaining = max(0.0, float(mission.budget_limit_usd) - _mission_spent_usd(db, mission_id))
    if parent_max_usd is None:
        return remaining
    return min(float(parent_max_usd), remaining) if remaining is not None else float(parent_max_usd)


def resolve_parent_permissions(
    db: Session,
    *,
    parent_agent: Agent,
    parent_claims: session_tokens.SessionClaims,
    mission_id: str | None,
    max_depth: int,
    parent_permissions: compiler.PermissionSet | None,
    parent_max_turns: int | None,
    parent_max_usd: float | None,
) -> compiler.PermissionSet:
    """Derive the parent agent's effective `PermissionSet` for downward attenuation."""
    if parent_permissions is not None:
        norm = compiler.normalize_permissions(parent_permissions)
        turns = norm.max_turns
        if parent_max_turns is not None:
            turns = int(parent_max_turns) if norm.max_turns is None else min(norm.max_turns, int(parent_max_turns))
        usd = norm.max_usd
        if parent_max_usd is not None:
            usd = float(parent_max_usd) if norm.max_usd is None else min(norm.max_usd, float(parent_max_usd))
        return compiler.PermissionSet(
            tools=norm.tools,
            paths=norm.paths,
            can_write=norm.can_write,
            can_network=norm.can_network,
            max_depth=norm.max_depth,
            max_turns=turns,
            max_usd=usd,
        )
    parent_role = db.get(AgentRole, parent_agent.role_id) if parent_agent.role_id else None
    parent_sdlc = get_sdlc_role(parent_role.name) if parent_role is not None else None
    tools = frozenset(parent_claims.tool_groups) or frozenset(parent_agent.capabilities or [])
    paths = frozenset(parent_sdlc.get("writable_globs") or ["."]) if parent_sdlc else frozenset({"."})
    can_write = (not bool(parent_sdlc.get("read_only", False))) if parent_sdlc else True
    rem_depth = max(1, max_depth - agent_depth(db, parent_agent))
    turns = int(parent_max_turns) if parent_max_turns is not None else DEFAULT_SUBAGENT_MAX_TURNS
    return compiler.normalize_permissions(
        compiler.PermissionSet(
            tools=tools,
            paths=paths,
            can_write=can_write,
            can_network=False,
            max_depth=rem_depth,
            max_turns=turns,
            max_usd=effective_parent_usd(db, mission_id, parent_max_usd),
        )
    )


def build_child_permissions(
    *,
    parent_perms: compiler.PermissionSet,
    sub_role: str,
    requested_tool_groups: list[str],
    writable_globs: Sequence[str] | None,
    max_turns: int | None,
    max_usd: float | None,
) -> compiler.PermissionSet:
    """Build the child's requested `PermissionSet` prior to strict attenuation."""
    sub_sdlc = get_sdlc_role(sub_role)
    can_write = (not bool(sub_sdlc.get("read_only", False))) if sub_sdlc else parent_perms.can_write
    if writable_globs is not None:
        paths = (
            frozenset(writable_globs)
            if writable_globs
            else (parent_perms.paths if not can_write else frozenset({"."}))
        )
    elif not can_write:
        paths = parent_perms.paths
    elif sub_sdlc and sub_sdlc.get("writable_globs"):
        clamped = compiler.attenuate_permissions(
            parent_perms,
            compiler.PermissionSet(
                tools=parent_perms.tools,
                paths=frozenset(sub_sdlc["writable_globs"]),
                can_write=parent_perms.can_write,
                max_depth=parent_perms.max_depth,
            ),
            strict=False,
        )
        paths = clamped.paths
    else:
        paths = parent_perms.paths
    return compiler.PermissionSet(
        tools=frozenset(requested_tool_groups),
        paths=paths,
        can_write=can_write,
        can_network=False,
        max_depth=max(0, parent_perms.max_depth - 1),
        max_turns=parent_perms.max_turns if max_turns is None else int(max_turns),
        max_usd=parent_perms.max_usd if max_usd is None else float(max_usd),
    )


def compile_sub_agent_assignment(
    db: Session,
    *,
    project_id: str,
    sub_agent_id: str,
    sub_role: str,
    display_name: str | None,
    parent_task: Task | None,
    parent_perms: compiler.PermissionSet,
    child_perms: compiler.PermissionSet,
) -> tuple[compiler.CompiledAssignment, list[dict[str, Any]], Any]:
    """Route skills for `sub_role` and compile a 5-tier attenuated assignment."""
    project = db.get(Project, project_id) or Project(
        id=project_id, name=project_id, root_path=".", quality_rules=[]
    )
    compile_task = parent_task or Task(
        id=f"sub-{sub_agent_id}"[:32],
        project_id=project_id,
        title=display_name or f"Sub-agent task ({sub_role})",
        component="root",
        touches=sorted(parent_perms.paths),
        description="",
        acceptance=[],
    )
    desc = str(getattr(compile_task, "description", "") or "").strip()
    task_text = f"{compile_task.title}\n{desc}".strip() if desc else str(compile_task.title)
    skills, skill_decision = compiler.route_assignment_skills(
        db, project_id=project_id, task_text=task_text, role=sub_role
    )
    sdlc_spec = get_sdlc_role(sub_role)
    role_rulebooks = list(sdlc_spec.get("mandatory_rulebooks", [])) if sdlc_spec else []
    compiled = compiler.compile_assignment(
        project,
        compile_task,
        child_perms,
        parent_permissions=parent_perms,
        skills=skills,
        role=sub_role,
        role_rulebooks=role_rulebooks,
        strict_attenuation=True,
    )
    return compiled, skills, skill_decision

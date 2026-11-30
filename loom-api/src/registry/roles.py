"""Agent role registry, schema validation, and idempotent default role seeder."""
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.exceptions import ValidationFailed
from lib.timeutil import new_id
from models.agent import AgentRole
from registry.risk import RISK_LEVELS
from registry.specialist_roles import SPECIALIST_ROLES

GLOBAL_ROLE_SCOPE = ""
_ROLE_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")

KNOWN_TOOL_GROUPS: frozenset[str] = frozenset({
    "tasks",
    "board",
    "knowledge",
    "git",
    "files",
    "spawn",
    "messages",
    "skills",
    "editor",
    "terminal",
    "tests",
    "quality",
    "build_run",
    "browser",
    "screenshots",
    "reporting",
    "orchestration",
})

DEFAULT_ROLES: tuple[dict[str, Any], ...] = (
    {
        "name": "research",
        "description": "Read-only codebase exploration, documentation lookup, and context gathering.",
        "allowed_tool_groups": ["knowledge", "files", "tasks", "messages"],
        "default_model_preset": "balanced",
        "risk_ceiling": "low",
    },
    {
        "name": "architecture",
        "description": "System design, module boundaries, API contracts, and technical decisions.",
        "allowed_tool_groups": ["knowledge", "files", "tasks", "board", "messages"],
        "default_model_preset": "reasoning",
        "risk_ceiling": "low",
    },
    {
        "name": "requirements",
        "description": "Requirements elicitation, acceptance criteria definition, and scope clarity.",
        "allowed_tool_groups": ["knowledge", "tasks", "board", "messages"],
        "default_model_preset": "balanced",
        "risk_ceiling": "low",
    },
    {
        "name": "backend",
        "description": "Server-side services, APIs, business logic, and data access implementation.",
        "allowed_tool_groups": ["files", "editor", "git", "tests", "quality", "tasks", "knowledge", "messages", "skills"],
        "default_model_preset": "coding",
        "risk_ceiling": "medium",
    },
    {
        "name": "frontend",
        "description": "Client-side UI components, state management, and dashboard views.",
        "allowed_tool_groups": ["files", "editor", "git", "tests", "quality", "tasks", "knowledge", "messages", "skills"],
        "default_model_preset": "coding",
        "risk_ceiling": "medium",
    },
    {
        "name": "database",
        "description": "Schema design, Alembic migrations, query optimization, and data integrity.",
        "allowed_tool_groups": ["files", "editor", "git", "tests", "tasks", "knowledge", "messages"],
        "default_model_preset": "coding",
        "risk_ceiling": "high",
    },
    {
        "name": "infrastructure",
        "description": "Containerization, networking, resource limits, and runtime configuration.",
        "allowed_tool_groups": ["files", "editor", "git", "terminal", "tasks", "knowledge", "messages"],
        "default_model_preset": "coding",
        "risk_ceiling": "high",
    },
    {
        "name": "devops",
        "description": "CI/CD pipelines, build automation, deployment workflows, and service health.",
        "allowed_tool_groups": ["files", "editor", "git", "terminal", "build_run", "tasks", "messages"],
        "default_model_preset": "coding",
        "risk_ceiling": "high",
    },
    {
        "name": "security",
        "description": "Threat modeling, secret scanning, access control review, and hardening.",
        "allowed_tool_groups": ["files", "knowledge", "quality", "tests", "tasks", "messages"],
        "default_model_preset": "reasoning",
        "risk_ceiling": "high",
    },
    {
        "name": "testing",
        "description": "Unit, property, integration, and end-to-end test authoring and execution.",
        "allowed_tool_groups": ["files", "editor", "tests", "quality", "tasks", "knowledge", "messages"],
        "default_model_preset": "coding",
        "risk_ceiling": "medium",
    },
    {
        "name": "performance",
        "description": "Benchmarking, profiling, latency analysis, and resource optimization.",
        "allowed_tool_groups": ["files", "tests", "terminal", "build_run", "tasks", "knowledge", "messages"],
        "default_model_preset": "coding",
        "risk_ceiling": "medium",
    },
    {
        "name": "documentation",
        "description": "Technical writing, API documentation, runbooks, and docs synchronization.",
        "allowed_tool_groups": ["files", "editor", "git", "knowledge", "tasks", "messages"],
        "default_model_preset": "fast",
        "risk_ceiling": "low",
    },
    {
        "name": "git_operations",
        "description": "Branching, worktree management, rebasing, conflict resolution, and merges.",
        "allowed_tool_groups": ["git", "files", "tasks", "messages"],
        "default_model_preset": "fast",
        "risk_ceiling": "medium",
    },
    {
        "name": "ui_ux",
        "description": "Visual layout, accessibility, design consistency, and user flows.",
        "allowed_tool_groups": ["files", "editor", "browser", "screenshots", "tasks", "knowledge", "messages"],
        "default_model_preset": "balanced",
        "risk_ceiling": "low",
    },
    {
        "name": "browser_automation",
        "description": "Headless browser navigation, UI interaction, and visual verification.",
        "allowed_tool_groups": ["browser", "screenshots", "build_run", "tests", "tasks", "messages"],
        "default_model_preset": "coding",
        "risk_ceiling": "medium",
    },
    {
        "name": "code_review",
        "description": "Static diff review, standards compliance, and maintainability feedback.",
        "allowed_tool_groups": ["files", "git", "quality", "knowledge", "tasks", "messages"],
        "default_model_preset": "reasoning",
        "risk_ceiling": "low",
    },
    {
        "name": "verification",
        "description": "Independent quality-gate execution, evidence collection, and acceptance checks.",
        "allowed_tool_groups": ["files", "tests", "quality", "git", "tasks", "board", "messages"],
        "default_model_preset": "reasoning",
        "risk_ceiling": "medium",
    },
)


def validate_role_spec(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate a role definition dict and return a normalized copy, or raise ValidationFailed."""
    name = payload.get("name")
    if not isinstance(name, str) or not _ROLE_NAME_RE.match(name):
        raise ValidationFailed(
            "role name must be 2-64 lowercase alphanumeric or underscore characters starting with a letter",
            field="name",
        )
    description = payload.get("description")
    if not isinstance(description, str) or not description.strip():
        raise ValidationFailed("role description must be a non-empty string", field="description")
    raw_groups = payload.get("allowed_tool_groups")
    if not isinstance(raw_groups, (list, tuple)):
        raise ValidationFailed("allowed_tool_groups must be a list of tool group names", field="allowed_tool_groups")
    tool_groups: list[str] = []
    for group in raw_groups:
        if not isinstance(group, str) or group not in KNOWN_TOOL_GROUPS:
            raise ValidationFailed(f"unknown tool group: {group!r}", field="allowed_tool_groups")
        if group not in tool_groups:
            tool_groups.append(group)
    risk_ceiling = payload.get("risk_ceiling", "medium")
    if not isinstance(risk_ceiling, str) or risk_ceiling not in RISK_LEVELS:
        raise ValidationFailed(
            f"risk_ceiling must be one of {', '.join(RISK_LEVELS)}",
            field="risk_ceiling",
        )
    preset = payload.get("default_model_preset", "")
    if not isinstance(preset, str):
        raise ValidationFailed("default_model_preset must be a string", field="default_model_preset")
    return {
        "name": name,
        "description": description.strip(),
        "allowed_tool_groups": tool_groups,
        "default_model_preset": preset.strip(),
        "risk_ceiling": risk_ceiling,
    }


def seed_default_roles(session: Session) -> list[AgentRole]:
    """Idempotently seed the 17 editable default agent roles in the global scope."""
    existing = {
        row.name: row
        for row in session.scalars(select(AgentRole).where(AgentRole.scope_key == GLOBAL_ROLE_SCOPE))
    }
    rows: list[AgentRole] = []
    for spec in (*DEFAULT_ROLES, *SPECIALIST_ROLES):
        normalized = validate_role_spec(spec)
        row = existing.get(normalized["name"])
        if row is None:
            row = AgentRole(
                id=f"role_{normalized['name']}",
                project_id=None,
                scope_key=GLOBAL_ROLE_SCOPE,
                name=normalized["name"],
                description=normalized["description"],
                allowed_tool_groups=normalized["allowed_tool_groups"],
                default_model_preset=normalized["default_model_preset"],
                risk_ceiling=normalized["risk_ceiling"],
                is_default=True,
            )
            session.add(row)
        rows.append(row)
    session.flush()
    return rows


def create_custom_role(session: Session, project_id: str | None, payload: dict[str, Any]) -> AgentRole:
    """Validate and insert a custom role scoped to a project or global scope."""
    normalized = validate_role_spec(payload)
    row = AgentRole(
        id=new_id("role"),
        project_id=project_id,
        scope_key=project_id or GLOBAL_ROLE_SCOPE,
        name=normalized["name"],
        description=normalized["description"],
        allowed_tool_groups=normalized["allowed_tool_groups"],
        default_model_preset=normalized["default_model_preset"],
        risk_ceiling=normalized["risk_ceiling"],
        is_default=False,
    )
    session.add(row)
    session.flush()
    return row

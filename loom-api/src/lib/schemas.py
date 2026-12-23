"""Request bodies validated at the API boundary."""
import re
from typing import Any

from pydantic import BaseModel, Field, field_validator

_ID = r"^[a-z0-9][a-z0-9._-]{1,63}$"


_ENV_NAME = r"^[A-Za-z_][A-Za-z0-9_]{0,63}$"


def _check_env(value: dict[str, str] | None) -> dict[str, str] | None:
    if value is None:
        return value
    if len(value) > 64:
        raise ValueError("at most 64 environment variables")
    for name, text in value.items():
        if not re.match(_ENV_NAME, name):
            raise ValueError(f"invalid environment variable name {name}")
        if len(text) > 2000:
            raise ValueError(f"value of {name} is too long")
    return value


class ProjectIn(BaseModel):
    id: str = Field(pattern=_ID)
    name: str = Field(min_length=1, max_length=160)
    root_path: str = Field(min_length=1, max_length=500)
    mount_path: str = ""
    description: str = ""
    quality_rules: list[str] = []
    context_files: list[str] = []
    agent_ids: list[str] = []
    worktree_root: str | None = Field(default=None, max_length=500)
    env_vars: dict[str, str] = {}
    board: dict[str, Any] = {}
    budget_cents: int | None = Field(default=None, ge=0)
    daily_spend_cap_cents: int | None = Field(default=None, ge=0, le=2_000_000_000)

    _env = field_validator("env_vars")(_check_env)


class ProjectPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    root_path: str | None = None
    mount_path: str | None = None
    status: str | None = Field(default=None, pattern="^(active|paused)$")
    autonomous: bool | None = None
    separation_of_duties: bool | None = None
    max_task_attempts: int | None = Field(default=None, ge=1, le=5)
    quality_rules: list[str] | None = None
    context_files: list[str] | None = None
    env_vars: dict[str, str] | None = None
    board: dict[str, Any] | None = None
    budget_cents: int | None = Field(default=None, ge=0)
    daily_spend_cap_cents: int | None = Field(default=None, ge=0, le=2_000_000_000)

    _env = field_validator("env_vars")(_check_env)


class AgentIn(BaseModel):
    id: str = Field(pattern=_ID)
    display_name: str = Field(min_length=1, max_length=120)
    runtime: str = Field(default="ide_panel", pattern="^(ide_panel|cline_cli|loom_agent)$")
    ide: str = ""
    model: str = ""
    capabilities: list[str] = []
    home_project_id: str | None = None
    max_concurrency: int = Field(default=1, ge=1, le=16)
    project_id: str | None = None
    role_id: str | None = Field(default=None, max_length=64)
    credential_pool_id: str | None = Field(default=None, max_length=64)
    model_preset: str = Field(default="", max_length=120)
    skills: list[str] = Field(default_factory=list, max_length=64)
    budget_cents: int | None = Field(default=None, ge=0)
    max_children: int | None = Field(default=None, ge=0, le=64)


class AgentPatch(BaseModel):
    display_name: str | None = None
    accepting_work: bool | None = None
    max_concurrency: int | None = Field(default=None, ge=1, le=16)
    home_project_id: str | None = None
    role_id: str | None = Field(default=None, max_length=64)
    credential_pool_id: str | None = Field(default=None, max_length=64)
    model: str | None = Field(default=None, max_length=120)
    model_preset: str | None = Field(default=None, max_length=120)
    skills: list[str] | None = Field(default=None, max_length=64)
    budget_cents: int | None = Field(default=None, ge=0)
    max_children: int | None = Field(default=None, ge=0, le=64)


class AgentCloneIn(BaseModel):
    id: str = Field(pattern=_ID)
    display_name: str = Field(min_length=1, max_length=120)


class TaskIn(BaseModel):
    project_id: str
    title: str = Field(min_length=3, max_length=240)
    description: str = ""
    acceptance: list[str] = []
    component: str = ""
    touches: list[str] = []
    depends_on: list[str] = []
    priority: int = Field(default=3, ge=1, le=5)
    parent_id: str | None = None
    mission_id: str | None = None


class TaskPatch(BaseModel):
    title: str | None = None
    description: str | None = None
    acceptance: list[str] | None = None
    touches: list[str] | None = None
    priority: int | None = Field(default=None, ge=1, le=5)


class AgentAction(BaseModel):
    agent_id: str
    note: str = ""


class MissionIn(BaseModel):
    project_id: str
    goal: str = Field(min_length=10, max_length=4000)
    autostart: bool = True


class MessageIn(BaseModel):
    recipient: str
    body: str = Field(min_length=1, max_length=20000)
    kind: str = "message"
    sender: str = "operator"
    project_id: str | None = None
    task_id: str | None = None


class ChatIn(BaseModel):
    """Request body for sending a message to the AIDE Orchestrator."""

    message: str = Field(min_length=1, max_length=8000)
    project_id: str | None = None
    provider: str | None = Field(default=None, max_length=60)
    model: str | None = Field(default=None, max_length=200)
    mode: str = Field(default="agent", max_length=24, pattern="^(ask|plan|agent|swarm|spec)$")
    reasoning_effort: str | None = Field(default=None, max_length=16, pattern="^(low|medium|high|xhigh)$")
    temperature: float = Field(default=0.35, ge=0.0, le=2.0)
    max_tokens: int = Field(default=4096, ge=64, le=32768)
    workflow_id: str | None = Field(default=None, max_length=64)
    thread_id: str | None = Field(default=None, max_length=64)
    mentions: list[str] = Field(default_factory=list, max_length=24)
    attachments: list[dict[str, Any]] = Field(default_factory=list, max_length=12)
    ai_settings: dict[str, Any] = Field(default_factory=dict)

    @field_validator("reasoning_effort", mode="before")
    @classmethod
    def _empty_effort_to_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class JobPatch(BaseModel):
    paused: bool | None = None
    enabled: bool | None = None
    interval_seconds: int | None = Field(default=None, ge=5, le=86400)


class RunnerHello(BaseModel):
    runner_id: str = Field(min_length=3, max_length=64)
    hostname: str = ""
    slots: int = Field(default=1, ge=1, le=16)
    busy: int = 0
    cline_version: str = ""
    active_runs: list[str] = []


class RunnerPoll(BaseModel):
    runner_id: str = Field(min_length=3, max_length=64)
    active_runs: list[str] = []


class RunnerClaim(BaseModel):
    runner_id: str
    max_runs: int = Field(default=1, ge=1, le=16)


class RunLogIn(BaseModel):
    runner_id: str
    lines: list[dict[str, Any]] = []


class RunFinishIn(BaseModel):
    runner_id: str
    exit_code: int | None = None
    finish_reason: str = ""
    result_text: str = ""
    usage: dict[str, Any] = {}
    error: str = ""
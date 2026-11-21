"""Request bodies validated at the API boundary."""
from typing import Any

from pydantic import BaseModel, Field

_ID = r"^[a-z0-9][a-z0-9._-]{1,63}$"


class ProjectIn(BaseModel):
    id: str = Field(pattern=_ID)
    name: str = Field(min_length=1, max_length=160)
    root_path: str = Field(min_length=1, max_length=500)
    mount_path: str = ""
    description: str = ""
    quality_rules: list[str] = []
    context_files: list[str] = []
    agent_ids: list[str] = []


class ProjectPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    root_path: str | None = None
    mount_path: str | None = None
    status: str | None = Field(default=None, pattern="^(active|paused)$")
    autonomous: bool | None = None
    quality_rules: list[str] | None = None
    context_files: list[str] | None = None


class AgentIn(BaseModel):
    id: str = Field(pattern=_ID)
    display_name: str = Field(min_length=1, max_length=120)
    runtime: str = Field(default="ide_panel", pattern="^(ide_panel|cline_cli)$")
    ide: str = ""
    model: str = ""
    capabilities: list[str] = []
    home_project_id: str | None = None
    max_concurrency: int = Field(default=1, ge=1, le=16)


class AgentPatch(BaseModel):
    display_name: str | None = None
    accepting_work: bool | None = None
    max_concurrency: int | None = Field(default=None, ge=1, le=16)
    home_project_id: str | None = None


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
    message: str = Field(min_length=1, max_length=8000)
    project_id: str | None = None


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
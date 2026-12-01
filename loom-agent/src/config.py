"""Harness settings from the environment. The only loom-agent module that reads it.

The Session_Token is the only credential an agent holds. No provider key is ever read here.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

DEFAULT_PATH = "/usr/local/bin:/usr/bin:/bin"
DEFAULT_ALLOWED_TOOLS = "file_read,file_list,file_write,shell,git"
HARD_TURN_CAP = 20
QUARANTINED_EXPLORER_MODE = "quarantined_explorer"


def _is_truthy(raw: str) -> bool:
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class ConfigError(ValueError):
    """The environment does not describe a runnable agent."""


def _number(environ: Mapping[str, str], name: str, default: float, low: float, high: float) -> float:
    raw = environ.get(name, "").strip()
    try:
        value = float(raw) if raw else default
    except ValueError:
        raise ConfigError(f"{name} must be a number") from None
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low:g} and {high:g}")
    return value


def _tools(raw: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(part.strip() for part in raw.split(",") if part.strip()))


@dataclass(frozen=True)
class Settings:
    """Everything the harness needs, validated once at start."""

    session_token: str
    mcp_url: str
    gateway_url: str
    workdir: str
    allowed_tools: tuple[str, ...]
    model_role: str
    max_steps: int
    command_timeout: float
    output_limit: int
    request_timeout: float
    git_author_name: str
    git_author_email: str
    home: str
    child_path: str
    quarantined_explorer: bool = False
    traceparent: str = ""

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if environ is None else environ
        token = env.get("LOOM_SESSION_TOKEN", "").strip()
        if not token:
            raise ConfigError("LOOM_SESSION_TOKEN is required")
        role = env.get("LOOM_AGENT_MODEL_ROLE", "orchestrator").strip() or "orchestrator"
        mode = env.get("LOOM_AGENT_MODE", "").strip().lower()
        quarantined = _is_truthy(env.get("LOOM_QUARANTINED_EXPLORER", "")) or mode == QUARANTINED_EXPLORER_MODE or role == QUARANTINED_EXPLORER_MODE
        raw_steps = int(_number(env, "LOOM_AGENT_MAX_STEPS", HARD_TURN_CAP, 1, 500))
        traceparent = env.get("TRACEPARENT", "").strip() or env.get("LOOM_TRACEPARENT", "").strip()
        return cls(
            session_token=token,
            mcp_url=env.get("LOOM_MCP_URL", "http://loom-mcp:8001/mcp/").strip(),
            gateway_url=env.get("LOOM_GATEWAY_URL", "http://loom-gateway:8002").strip().rstrip("/"),
            workdir=env.get("LOOM_WORKDIR", "/work").strip() or "/work",
            allowed_tools=_tools(env.get("LOOM_ALLOWED_TOOLS", DEFAULT_ALLOWED_TOOLS)),
            model_role=role,
            max_steps=min(raw_steps, HARD_TURN_CAP),
            command_timeout=_number(env, "LOOM_AGENT_COMMAND_TIMEOUT", 120, 1, 3600),
            output_limit=int(_number(env, "LOOM_AGENT_OUTPUT_LIMIT", 20000, 256, 1_000_000)),
            request_timeout=_number(env, "LOOM_AGENT_REQUEST_TIMEOUT", 120, 1, 900),
            git_author_name=env.get("LOOM_GIT_AUTHOR_NAME", "Loom Agent").strip() or "Loom Agent",
            git_author_email=env.get("LOOM_GIT_AUTHOR_EMAIL", "agent@loom.invalid").strip(),
            home=env.get("LOOM_AGENT_HOME", "/tmp").strip() or "/tmp",  # NOSONAR S5443: /tmp is the private tmpfs of this one sandbox container, shared with no other process
            child_path=env.get("PATH", "").strip() or DEFAULT_PATH,
            quarantined_explorer=quarantined,
            traceparent=traceparent,
        )

    def child_env(self) -> dict[str, str]:
        """Environment for child processes: no token, no URL, nothing beyond what a tool needs."""
        return {"PATH": self.child_path, "HOME": self.home, "LANG": "C.UTF-8", "TERM": "dumb",
                "PYTHONDONTWRITEBYTECODE": "1", "GIT_TERMINAL_PROMPT": "0"}

"""Per-Attempt Session_Token wrapper issuing scoped Task-8.2 JWTs (task 7.8 + 8.2).

Delegates to `rbac.session_tokens.issue_session_token` so sandboxed agents receive a standard
`agent-session` JWT accepted by both `loom-mcp` (with RFC 8707 `aud`/`resource` binding and
`tool_groups`) and `loom-gateway`, while keeping `issue`/`verify` compatible with sandbox tests.
"""
from datetime import datetime
from typing import Any

import jwt

from config import settings
from rbac import session_tokens

ALGORITHM = session_tokens.ALGORITHM
PURPOSE = session_tokens.TOKEN_PURPOSE
SCOPE = "attempt:report"
SANDBOX_TOOL_GROUPS: tuple[str, ...] = (
    "tasks",
    "board",
    "knowledge",
    "git",
    "files",
    "skills",
    "tests",
    "quality",
    "messages",
    "monitoring",
)


def _mcp_resource() -> str:
    return (settings.mcp_url or "http://loom-mcp:8001/mcp").rstrip("/")


def issue(*, project_id: str, task_id: str, attempt_id: str, agent_id: str, ttl_seconds: int,
          now: datetime | None = None, tool_groups: tuple[str, ...] = SANDBOX_TOOL_GROUPS) -> str:
    """Sign a scoped `agent-session` Session_Token for one Attempt, bound to the MCP resource."""
    resource = _mcp_resource()
    return session_tokens.issue_session_token(
        agent_id=agent_id,
        project_id=project_id,
        attempt_id=attempt_id,
        tool_groups=tool_groups,
        attempt_timeout_seconds=max(60, ttl_seconds),
        now=now,
        aud=resource,
        resource=resource,
        extra_claims={"task_id": task_id, "scope": SCOPE},
    )


def verify(token: str | None) -> dict[str, Any] | None:
    """Return claims of a valid, unexpired sandbox Session_Token (without requiring Valkey in unit tests)."""
    if not token:
        return None
    try:
        raw = jwt.decode(
            token,
            session_tokens._secret(),
            algorithms=[ALGORITHM],
            options={"require": list(session_tokens.REQUIRED_CLAIMS), "verify_aud": False},
        )
    except jwt.PyJWTError:
        return None
    if raw.get("purpose") != PURPOSE:
        return None
    return {
        **raw,
        "sub": raw["attempt_id"],
        "pid": raw["project_id"],
        "tid": raw.get("task_id", ""),
        "aid": raw["agent_id"],
        "scope": raw.get("scope", SCOPE),
    }

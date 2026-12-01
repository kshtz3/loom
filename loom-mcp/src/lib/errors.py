"""Structured MCP error types and envelope helpers backed by loom_common."""
from typing import Any

from loom_common.errors import (
    AuthenticationError,
    AuthorizationError,
    LoomError,
    NotFoundError,
    ValidationFailed,
    error_envelope,
    exception_to_response,
    success_envelope,
)


class UnknownToolError(NotFoundError):
    """The requested MCP tool name is not registered."""

    code = "unknown_tool"


class ToolGroupUnauthorizedError(AuthorizationError):
    """The caller's verified tool_groups claim does not permit the tool's group."""

    code = "tool_group_forbidden"


class CrossProjectAccessError(AuthorizationError):
    """The caller attempted to access or target a project outside its token scope."""

    code = "cross_project_forbidden"

    def __init__(
        self,
        message: str = "Cross-project access is forbidden",
        field: str | None = "project_id",
        retryable: bool | None = False,
    ) -> None:
        super().__init__(message, field=field, retryable=retryable)


class RateLimitExceededError(LoomError):
    """The caller's MCP API key exceeded its configured per-minute rate limit."""

    status_code = 429
    code = "rate_limit_exceeded"
    retryable = True


def tool_success(data: Any) -> dict[str, Any]:
    """Wrap a successful tool result in the shared Loom envelope."""
    return success_envelope(data)


def tool_error(exc: BaseException) -> dict[str, Any]:
    """Convert any exception into a structured Loom error envelope."""
    _, envelope = exception_to_response(exc)
    return envelope


def validation_error(message: str, field: str | None = None) -> dict[str, Any]:
    """Build a structured validation failure envelope for a failing parameter."""
    return tool_error(ValidationFailed(message, field=field))


__all__ = [
    "AuthenticationError",
    "CrossProjectAccessError",
    "LoomError",
    "RateLimitExceededError",
    "ToolGroupUnauthorizedError",
    "UnknownToolError",
    "ValidationFailed",
    "error_envelope",
    "tool_error",
    "tool_success",
]

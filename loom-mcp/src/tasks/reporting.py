"""Identity and Attempt reporting MCP tools for sandboxed loom-agent containers."""
from typing import Any

from lib import client as api_client
from lib.auth import get_current_identity
from lib.errors import AuthenticationError, ValidationFailed
from lib.spec import ToolSpec


def _resolve_attempt_id(attempt_id: str | None) -> str:
    if isinstance(attempt_id, str) and attempt_id.strip():
        return attempt_id.strip()
    identity = get_current_identity()
    if identity is not None and identity.attempt_id:
        return identity.attempt_id
    raise AuthenticationError("missing attempt_id in caller session")


def _whoami(attempt_id: str | None = None, agent_id: str | None = None, project_id: str | None = None) -> dict[str, Any]:
    """Return the caller's verified identity, active task specification, and activated skills."""
    resolved_attempt = _resolve_attempt_id(attempt_id)
    identity = get_current_identity()
    ctx = api_client.call("GET", f"/api/attempts/{resolved_attempt}")
    if isinstance(ctx, dict) and "error" in ctx and "task" not in ctx:
        raise ValidationFailed(str(ctx.get("detail") or "attempt context unavailable"), field="attempt_id")
    return {
        "agent_id": agent_id or (identity.agent_id if identity else ctx.get("agent_id", "")),
        "project_id": project_id or (identity.project_id if identity else ctx.get("project_id", "")),
        "attempt_id": resolved_attempt,
        "tool_groups": list(identity.tool_groups) if identity else [],
        "task_id": ctx.get("task_id", ""),
        "task": ctx.get("task"),
        "skill_activations": ctx.get("skill_activations", []),
    }


def _report_progress(note: str, step: int = 0, attempt_id: str | None = None) -> Any:
    """Record heartbeat/progress for the active Attempt and check for stop requests."""
    resolved = _resolve_attempt_id(attempt_id)
    return api_client.call("POST", f"/api/attempts/{resolved}/report", {"kind": "progress", "note": note, "step": step})


def _report_evidence(kind: str, summary: str, data: dict[str, Any] | None = None, attempt_id: str | None = None) -> Any:
    """Attach structured work evidence for the active Attempt."""
    resolved = _resolve_attempt_id(attempt_id)
    return api_client.call(
        "POST",
        f"/api/attempts/{resolved}/report",
        {"kind": "evidence", "evidence_kind": kind, "summary": summary, "data": data or {}},
    )


def _report_completion(summary: str, attempt_id: str | None = None) -> Any:
    """Report successful task completion for the active Attempt."""
    resolved = _resolve_attempt_id(attempt_id)
    return api_client.call("POST", f"/api/attempts/{resolved}/report", {"kind": "complete", "summary": summary})


def _report_failure(reason: str, attempt_id: str | None = None) -> Any:
    """Report explicit task failure for the active Attempt so retries count cleanly."""
    resolved = _resolve_attempt_id(attempt_id)
    return api_client.call("POST", f"/api/attempts/{resolved}/report", {"kind": "fail", "reason": reason})


REPORTING_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="identity.whoami",
        group="tasks",
        description="Return verified agent, project, attempt, task, and activated skill context.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        risk_class="low",
        handler=_whoami,
    ),
    ToolSpec(
        name="reporting.report_progress",
        group="tasks",
        description="Record attempt progress note and check whether a stop has been requested.",
        input_schema={
            "type": "object",
            "properties": {
                "note": {"type": "string"},
                "step": {"type": "integer", "minimum": 0, "default": 0},
            },
            "required": ["note"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_report_progress,
    ),
    ToolSpec(
        name="reporting.report_evidence",
        group="tasks",
        description="Record action or verification evidence produced during the active Attempt.",
        input_schema={
            "type": "object",
            "properties": {
                "kind": {"type": "string"},
                "summary": {"type": "string"},
                "data": {"type": "object"},
            },
            "required": ["kind", "summary"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_report_evidence,
    ),
    ToolSpec(
        name="reporting.report_completion",
        group="tasks",
        description="Report task completion summary at the end of a sandbox Attempt.",
        input_schema={
            "type": "object",
            "properties": {"summary": {"type": "string"}},
            "required": ["summary"],
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_report_completion,
    ),
    ToolSpec(
        name="reporting.report_failure",
        group="tasks",
        description="Report explicit task failure reason for the active Attempt.",
        input_schema={
            "type": "object",
            "properties": {"reason": {"type": "string"}},
            "required": ["reason"],
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_report_failure,
    ),
)

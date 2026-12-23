"""Grouped MCP tool registry, caller tool_groups filtering, and structured dispatch."""
import inspect
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from board.tools import GROUP_TOOLS as BOARD_TOOLS
from files.tools import GROUP_TOOLS as FILES_TOOLS
from git.tools import GROUP_TOOLS as GIT_TOOLS
from ide.exec_tools import TERMINAL_TESTS_BUILD_TOOLS
from ide.tools import EDITOR_QUALITY_BROWSER_TOOLS
from knowledge.tools import GROUP_TOOLS as KNOWLEDGE_TOOLS
from lib.auth import CallerIdentity, verify_caller_token
from lib.errors import (
    ToolGroupUnauthorizedError,
    UnknownToolError,
    ValidationFailed,
    tool_error,
    tool_success,
)
from lib.pinning import ensure_no_hidden_control_chars
from lib.scope import bind_execution_context, resolve_scoped_args
from lib.spec import RISK_LEVELS, TOOL_GROUPS, ToolSpec
from lib.telemetry import execute_tool_span
from loom_common.errors import NotImplementedYet
from messages.tools import GROUP_TOOLS as MESSAGES_TOOLS
from monitoring.tools import MONITORING_TOOLS
from skills.tools import GROUP_TOOLS as SKILLS_TOOLS
from spawn.tools import GROUP_TOOLS as SPAWN_TOOLS
from tasks.tools import GROUP_TOOLS as TASKS_TOOLS


def _validate_spec(spec: ToolSpec) -> None:
    if not isinstance(spec.name, str) or not spec.name.strip():
        raise ValidationFailed("Tool name must be a non-empty string", field="name")
    ensure_no_hidden_control_chars(spec.name, field="name")
    if spec.group not in TOOL_GROUPS:
        raise ValidationFailed(f"Unknown tool group: {spec.group}", field="group")
    if spec.risk_class not in RISK_LEVELS:
        raise ValidationFailed(f"Invalid risk_class: {spec.risk_class}", field="risk_class")
    if not isinstance(spec.description, str) or not spec.description.strip():
        raise ValidationFailed(f"Tool '{spec.name}' must have a description", field="description")
    ensure_no_hidden_control_chars(spec.description, field="description")
    if not isinstance(spec.input_schema, dict) or not spec.input_schema:
        raise ValidationFailed(f"Tool '{spec.name}' must have a JSON schema", field="input_schema")
    ensure_no_hidden_control_chars(spec.input_schema, field="input_schema")


def register_tool(spec: ToolSpec, registry: dict[str, ToolSpec] | None = None) -> ToolSpec:
    """Validate and register a ToolSpec into the target registry."""
    _validate_spec(spec)
    target = TOOLS if registry is None else registry
    if spec.name in target:
        raise ValidationFailed(f"Duplicate tool name: {spec.name}", field="name")
    target[spec.name] = spec
    return spec


def _build_registry() -> dict[str, ToolSpec]:
    built: dict[str, ToolSpec] = {}
    for group_tools in (
        TASKS_TOOLS,
        BOARD_TOOLS,
        KNOWLEDGE_TOOLS,
        GIT_TOOLS,
        FILES_TOOLS,
        SPAWN_TOOLS,
        MESSAGES_TOOLS,
        SKILLS_TOOLS,
        EDITOR_QUALITY_BROWSER_TOOLS,
        TERMINAL_TESTS_BUILD_TOOLS,
        MONITORING_TOOLS,
    ):
        for spec in group_tools:
            register_tool(spec, built)
    return built


TOOLS: dict[str, ToolSpec] = _build_registry()


def extract_tool_groups(claims: Mapping[str, Any] | Any) -> tuple[str, ...]:
    """Extract and validate the verified tool_groups claim from a mapping or claims object."""
    if claims is None:
        raise ValidationFailed("Missing verified session claims", field="tool_groups")
    raw = claims.get("tool_groups") if isinstance(claims, Mapping) else getattr(claims, "tool_groups", None)
    if raw is None or isinstance(raw, (str, bytes)) or not isinstance(raw, Iterable):
        raise ValidationFailed("tool_groups claim must be a sequence of group names", field="tool_groups")
    groups: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ValidationFailed("Each tool_groups entry must be a non-empty string", field="tool_groups")
        name = item.strip()
        if name not in groups:
            groups.append(name)
    return tuple(groups)


def filter_tools_by_groups(
    allowed_groups: Iterable[str],
    registry: Mapping[str, ToolSpec] | None = None,
) -> dict[str, ToolSpec]:
    """Return only the tools whose group belongs to allowed_groups."""
    source = TOOLS if registry is None else registry
    allowed = {g for g in allowed_groups if g in TOOL_GROUPS}
    return {name: spec for name, spec in source.items() if spec.group in allowed}


def list_tools_for_caller(
    claims: Mapping[str, Any] | Any,
    registry: Mapping[str, ToolSpec] | None = None,
) -> list[ToolSpec]:
    """List ToolSpecs exposed to a caller based on its verified tool_groups and allowed_tools."""
    allowed_groups = extract_tool_groups(claims)
    filtered = filter_tools_by_groups(allowed_groups, registry)
    raw_allowed = claims.get("allowed_tools") if isinstance(claims, Mapping) else getattr(claims, "allowed_tools", None)
    if raw_allowed is not None:
        allowed_names = {item for item in raw_allowed if isinstance(item, str) and item.strip()}
        return [spec for spec in filtered.values() if spec.name in allowed_names]
    return list(filtered.values())


def authorize_tool_call(
    tool_name: str,
    allowed_groups: Iterable[str] | CallerIdentity,
    registry: Mapping[str, ToolSpec] | None = None,
) -> ToolSpec:
    """Resolve tool_name and verify the caller's tool_groups and allowed_tools permit it."""
    if not isinstance(tool_name, str) or not tool_name.strip():
        raise ValidationFailed("Tool name must be a non-empty string", field="tool")
    source = TOOLS if registry is None else registry
    spec = source.get(tool_name)
    if spec is None:
        raise UnknownToolError(f"Unknown MCP tool: {tool_name}", field="tool")
    raw_groups = allowed_groups.tool_groups if isinstance(allowed_groups, CallerIdentity) else allowed_groups
    allowed = {g for g in raw_groups if g in TOOL_GROUPS}
    if spec.group not in allowed:
        raise ToolGroupUnauthorizedError(
            f"Caller tool_groups do not permit group '{spec.group}' for tool '{tool_name}'",
            field="tool_groups",
        )
    if isinstance(allowed_groups, CallerIdentity) and allowed_groups.allowed_tools is not None:
        if spec.name not in allowed_groups.allowed_tools:
            raise ToolGroupUnauthorizedError(
                f"Caller API key does not permit tool '{tool_name}'",
                field="allowed_tools",
            )
    return spec


def _resolve_caller(
    claims: Mapping[str, Any] | CallerIdentity | Any,
    token: str | None,
    signing_key: str | None,
    valkey_client: Any,
    tool_group_lookup: Mapping[str, str],
    api_verifier: Callable[[str], Mapping[str, Any]] | None,
) -> tuple[CallerIdentity | None, Any]:
    if token is not None:
        identity = verify_caller_token(
            token,
            signing_key=signing_key or "",
            valkey_client=valkey_client,
            tool_group_lookup=tool_group_lookup,
            api_verifier=api_verifier,
        )
        return identity, identity
    if isinstance(claims, CallerIdentity):
        return claims, claims
    return None, claims


def dispatch_tool(
    tool_name: str,
    arguments: dict[str, Any] | None,
    claims: Mapping[str, Any] | CallerIdentity | Any = None,
    registry: Mapping[str, ToolSpec] | None = None,
    *,
    token: str | None = None,
    signing_key: str | None = None,
    valkey_client: Any = None,
    api_verifier: Callable[[str], Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Authorize and execute a synchronous MCP tool call, returning a structured Loom envelope."""
    try:
        source = TOOLS if registry is None else registry
        lookup = {name: spec.group for name, spec in source.items()}
        identity, caller_claims = _resolve_caller(claims, token, signing_key, valkey_client, lookup, api_verifier)
        allowed_groups = extract_tool_groups(caller_claims)
        auth_subject: Iterable[str] | CallerIdentity = (
            caller_claims if isinstance(caller_claims, CallerIdentity) else allowed_groups
        )
        spec = authorize_tool_call(tool_name, auth_subject, registry)
        if arguments is not None and not isinstance(arguments, dict):
            raise ValidationFailed("Tool arguments must be a JSON object", field="arguments")
        scoped_args = resolve_scoped_args(identity, arguments) if identity is not None else dict(arguments or {})
        if spec.handler is None:
            raise NotImplementedYet(f"Tool '{tool_name}' has no registered handler", field="tool")
        if inspect.iscoroutinefunction(spec.handler):
            raise ValidationFailed(f"Tool '{tool_name}' requires async dispatch", field="tool")
        call_args = bind_execution_context(spec.handler, identity, scoped_args) if identity is not None else scoped_args
        project_id = identity.project_id if identity is not None else scoped_args.get("project_id")
        agent_id = identity.agent_id if identity is not None else scoped_args.get("agent_id")
        with execute_tool_span(
            spec.name,
            group=spec.group,
            risk_class=spec.risk_class,
            project_id=project_id if isinstance(project_id, str) else None,
            agent_id=agent_id if isinstance(agent_id, str) else None,
        ):
            result = spec.handler(**call_args)
        return tool_success(result)
    except TypeError as exc:
        return tool_error(ValidationFailed(f"Invalid arguments for '{tool_name}': {exc}", field="arguments"))
    except Exception as exc:
        return tool_error(exc)


__all__ = [
    "RISK_LEVELS",
    "TOOL_GROUPS",
    "TOOLS",
    "ToolSpec",
    "authorize_tool_call",
    "dispatch_tool",
    "extract_tool_groups",
    "filter_tools_by_groups",
    "list_tools_for_caller",
    "register_tool",
]

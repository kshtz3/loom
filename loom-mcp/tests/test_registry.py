"""Unit tests for the grouped loom-mcp tool registry, filtering, and structured errors."""
from dataclasses import dataclass

import pytest

from hygiene.check_mcp_docs import inspect_tools
from lib.errors import ToolGroupUnauthorizedError, UnknownToolError
from lib.spec import RISK_LEVELS, TOOL_GROUPS, ToolSpec
from registry import (
    TOOLS,
    authorize_tool_call,
    dispatch_tool,
    filter_tools_by_groups,
    list_tools_for_caller,
    register_tool,
)

EXPECTED_GROUPS = {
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
    "monitoring",
}
ERROR_KEYS = {"code", "message", "field", "retryable"}


@dataclass(frozen=True)
class _FakeClaims:
    tool_groups: tuple[str, ...]


def test_all_seven_groups_present_and_documented() -> None:
    """Every required tool group is registered and passes the MCP doc completeness check."""
    present_groups = {spec.group for spec in TOOLS.values()}
    assert present_groups == EXPECTED_GROUPS
    assert set(TOOL_GROUPS) == EXPECTED_GROUPS
    assert inspect_tools(TOOLS) == []
    for name, spec in TOOLS.items():
        assert spec.name == name
        assert spec.group in EXPECTED_GROUPS
        assert spec.risk_class in RISK_LEVELS
        assert isinstance(spec.description, str) and spec.description.strip()
        assert isinstance(spec.input_schema, dict) and spec.input_schema


def test_filter_tools_by_groups_restricts_to_allowed_groups() -> None:
    """Only tools belonging to the caller's verified tool_groups are exposed."""
    filtered = filter_tools_by_groups(["tasks", "git", "nonexistent_group"])
    assert filtered
    assert {spec.group for spec in filtered.values()} == {"tasks", "git"}
    assert "send_message" not in filtered
    assert "read_file" not in filtered


def test_filter_tools_empty_groups_exposes_nothing() -> None:
    """An empty tool_groups list exposes zero tools."""
    assert filter_tools_by_groups([]) == {}


def test_list_tools_for_caller_supports_mapping_and_claims_object() -> None:
    """list_tools_for_caller accepts both dict claims and object claims with tool_groups."""
    from_dict = list_tools_for_caller({"tool_groups": ["board"]})
    from_obj = list_tools_for_caller(_FakeClaims(tool_groups=("board",)))
    assert [t.name for t in from_dict] == [t.name for t in from_obj]
    assert {t.group for t in from_dict} == {"board"}


def test_unknown_tool_returns_structured_error_envelope() -> None:
    """Dispatching an unregistered tool returns a structured unknown_tool error."""
    reply = dispatch_tool("does_not_exist", {}, {"tool_groups": ["tasks"]})
    assert reply["data"] is None
    error = reply["error"]
    assert set(error.keys()) == ERROR_KEYS
    assert error["code"] == "unknown_tool"
    assert error["field"] == "tool"
    assert error["retryable"] is False
    assert "does_not_exist" in error["message"]


def test_unauthorized_group_returns_structured_error_envelope() -> None:
    """Dispatching a tool outside the caller's tool_groups returns tool_group_forbidden."""
    reply = dispatch_tool("git_status", {"project_id": "proj-1"}, {"tool_groups": ["tasks", "board"]})
    assert reply["data"] is None
    error = reply["error"]
    assert set(error.keys()) == ERROR_KEYS
    assert error["code"] == "tool_group_forbidden"
    assert error["field"] == "tool_groups"
    assert error["retryable"] is False
    assert "git" in error["message"]


def test_authorize_tool_call_raises_typed_exceptions() -> None:
    """authorize_tool_call raises UnknownToolError and ToolGroupUnauthorizedError."""
    with pytest.raises(UnknownToolError) as exc_unknown:
        authorize_tool_call("missing_tool", ["tasks"])
    assert exc_unknown.value.field == "tool"

    with pytest.raises(ToolGroupUnauthorizedError) as exc_forbidden:
        authorize_tool_call("read_file", ["tasks"])
    assert exc_forbidden.value.field == "tool_groups"


def test_missing_or_invalid_claims_returns_validation_error() -> None:
    """Missing or malformed tool_groups claim fails closed with a structured validation error."""
    for bad_claims in (None, {}, {"tool_groups": "tasks"}, {"tool_groups": [""]}):
        reply = dispatch_tool("my_tasks", {"agent_id": "a1"}, bad_claims)
        assert reply["data"] is None
        error = reply["error"]
        assert set(error.keys()) == ERROR_KEYS
        assert error["code"] == "validation_failed"
        assert error["field"] == "tool_groups"
        assert error["retryable"] is False


def test_invalid_arguments_and_not_implemented_return_structured_errors() -> None:
    """Bad arguments and unimplemented skeleton handlers return structured error envelopes."""
    bad_args = dispatch_tool("git_status", ["not-a-dict"], {"tool_groups": ["git"]})  # type: ignore[arg-type]
    assert bad_args["data"] is None
    assert bad_args["error"]["code"] == "validation_failed"
    assert bad_args["error"]["field"] == "arguments"

    from loom_common.errors import NotImplementedYet

    local_registry: dict[str, ToolSpec] = {}
    register_tool(
        ToolSpec(
            name="stub_tool",
            group="git",
            description="Unimplemented stub tool.",
            input_schema={"type": "object", "properties": {"project_id": {"type": "string"}}},
            risk_class="low",
            handler=lambda project_id="": (_ for _ in ()).throw(NotImplementedYet("stub is not wired", field="tool")),
        ),
        local_registry,
    )
    not_impl = dispatch_tool("stub_tool", {"project_id": "proj-1"}, {"tool_groups": ["git"]}, local_registry)
    assert not_impl["data"] is None
    assert not_impl["error"]["code"] == "not_implemented"
    assert not_impl["error"]["field"] == "tool"
    assert not_impl["error"]["retryable"] is False


def test_dispatch_tool_success_envelope() -> None:
    """A permitted tool call returns the shared success envelope."""
    local_registry: dict[str, ToolSpec] = {}
    register_tool(
        ToolSpec(
            name="echo_task",
            group="tasks",
            description="Echo a task id for testing.",
            input_schema={
                "type": "object",
                "properties": {"task_id": {"type": "string"}},
                "required": ["task_id"],
            },
            risk_class="low",
            handler=lambda task_id: {"task_id": task_id},
        ),
        local_registry,
    )
    reply = dispatch_tool("echo_task", {"task_id": "t-1"}, {"tool_groups": ["tasks"]}, local_registry)
    assert reply == {"data": {"task_id": "t-1"}, "error": None}

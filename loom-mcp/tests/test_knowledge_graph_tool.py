"""Unit tests for the knowledge.graph_neighbors MCP tool (Task 14.1)."""
from typing import Any

import pytest

from knowledge import tools as knowledge_tools
from lib.auth import CallerIdentity
from lib.errors import CrossProjectAccessError, ToolGroupUnauthorizedError, ValidationFailed
from registry import TOOLS, authorize_tool_call, dispatch_tool, list_tools_for_caller


def _identity(
    groups: tuple[str, ...] = ("knowledge",),
    project_id: str = "proj-1",
) -> CallerIdentity:
    return CallerIdentity(
        agent_id="ag-1",
        project_id=project_id,
        attempt_id="att-1",
        tool_groups=groups,
        jti="jti-1",
    )


def test_graph_neighbors_registered_with_schema_and_description() -> None:
    """knowledge.graph_neighbors is registered in TOOLS with complete metadata and schema."""
    spec = TOOLS.get("knowledge.graph_neighbors")
    assert spec is not None
    assert spec.group == "knowledge"
    assert spec.risk_class == "low"
    assert isinstance(spec.description, str) and spec.description.strip()
    schema = spec.input_schema
    assert schema["type"] == "object"
    assert set(schema["required"]) == {"project_id", "symbol"}
    assert schema["additionalProperties"] is False
    for key in ("project_id", "symbol", "depth", "direction", "edge_type", "limit"):
        assert key in schema["properties"]


def test_graph_neighbors_group_authorization() -> None:
    """Only callers with the knowledge tool group can see or authorize knowledge.graph_neighbors."""
    allowed = {t.name for t in list_tools_for_caller(_identity(("knowledge",)))}
    assert "knowledge.graph_neighbors" in allowed

    denied = {t.name for t in list_tools_for_caller(_identity(("tasks",)))}
    assert "knowledge.graph_neighbors" not in denied

    spec = authorize_tool_call("knowledge.graph_neighbors", _identity(("knowledge",)))
    assert spec.name == "knowledge.graph_neighbors"

    with pytest.raises(ToolGroupUnauthorizedError):
        authorize_tool_call("knowledge.graph_neighbors", _identity(("tasks",)))


def test_graph_neighbors_dispatch_calls_api_and_returns_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """dispatch_tool forwards validated query params to GET /api/projects/{project_id}/knowledge/graph."""
    captured: dict[str, Any] = {}

    def _fake_call(
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        captured["method"] = method
        captured["path"] = path
        captured["body"] = body
        captured["params"] = params
        return {
            "project_id": "proj-1",
            "symbol": "dispatch_tool",
            "nodes": [{"id": "n1", "name": "dispatch_tool"}],
            "edges": [{"source": "n1", "target": "n2", "edge_type": "calls"}],
        }

    monkeypatch.setattr(knowledge_tools.api_client, "call", _fake_call)

    reply = dispatch_tool(
        "knowledge.graph_neighbors",
        {
            "project_id": "proj-1",
            "symbol": " dispatch_tool ",
            "depth": 2,
            "direction": "outgoing",
            "edge_type": "calls",
            "limit": 25,
        },
        claims=_identity(("knowledge",), project_id="proj-1"),
    )

    assert reply["error"] is None
    assert reply["data"]["symbol"] == "dispatch_tool"
    assert captured == {
        "method": "GET",
        "path": "/api/projects/proj-1/knowledge/graph",
        "body": None,
        "params": {
            "symbol": "dispatch_tool",
            "depth": 2,
            "direction": "outgoing",
            "limit": 25,
            "edge_type": "calls",
        },
    }


def test_graph_neighbors_blocks_cross_project_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cross-project project_id values and path traversal attempts are rejected."""
    called = False

    def _fail_if_called(*args: Any, **kwargs: Any) -> Any:
        nonlocal called
        called = True
        return {}

    monkeypatch.setattr(knowledge_tools.api_client, "call", _fail_if_called)

    reply = dispatch_tool(
        "knowledge.graph_neighbors",
        {"project_id": "proj-other", "symbol": "dispatch_tool"},
        claims=_identity(("knowledge",), project_id="proj-1"),
    )
    assert reply["data"] is None
    assert reply["error"]["code"] == "cross_project_forbidden"
    assert reply["error"]["field"] == "project_id"
    assert called is False

    for bad_pid in ("../proj-2", "proj-1/sub", "proj-1\\sub"):
        with pytest.raises(CrossProjectAccessError):
            knowledge_tools.graph_neighbors(project_id=bad_pid, symbol="foo")
    assert called is False


@pytest.mark.parametrize(
    ("kwargs", "expected_field"),
    [
        ({"project_id": "   ", "symbol": "foo"}, "project_id"),
        ({"project_id": "proj-1", "symbol": "   "}, "symbol"),
        ({"project_id": "proj-1", "symbol": "foo", "depth": 0}, "depth"),
        ({"project_id": "proj-1", "symbol": "foo", "depth": 6}, "depth"),
        ({"project_id": "proj-1", "symbol": "foo", "depth": True}, "depth"),
        ({"project_id": "proj-1", "symbol": "foo", "direction": "sideways"}, "direction"),
        ({"project_id": "proj-1", "symbol": "foo", "limit": 0}, "limit"),
        ({"project_id": "proj-1", "symbol": "foo", "limit": 201}, "limit"),
        ({"project_id": "proj-1", "symbol": "foo", "limit": False}, "limit"),
        ({"project_id": "proj-1", "symbol": "foo", "edge_type": "  "}, "edge_type"),
    ],
)
def test_graph_neighbors_validates_inputs(
    kwargs: dict[str, Any],
    expected_field: str,
) -> None:
    """Invalid arguments raise ValidationFailed naming the offending field."""
    with pytest.raises(ValidationFailed) as exc_info:
        knowledge_tools.graph_neighbors(**kwargs)
    assert exc_info.value.field == expected_field

"""Tests for identity.whoami, reporting.*, and skills.* MCP aliases."""
from lib.auth import CallerIdentity
from registry import TOOLS, dispatch_tool, list_tools_for_caller
from tasks import reporting


def _identity() -> CallerIdentity:
    return CallerIdentity(
        agent_id="ag-sbx",
        project_id="proj-sbx",
        attempt_id="att-sbx",
        tool_groups=("tasks", "skills"),
        jti="jti-sbx",
    )


def test_reporting_and_skill_alias_tools_registered_and_exposed() -> None:
    names = {t.name for t in list_tools_for_caller(_identity())}
    assert {
        "identity.whoami",
        "reporting.report_progress",
        "reporting.report_evidence",
        "reporting.report_completion",
        "reporting.report_failure",
        "skills.describe_skill",
        "skills.load_resource",
    }.issubset(names)
    assert TOOLS["identity.whoami"].group == "tasks"
    assert TOOLS["reporting.report_failure"].group == "tasks"


def test_whoami_and_reporting_dispatch_uses_attempt_context(monkeypatch) -> None:
    calls: list[tuple[str, str, dict | None]] = []

    def fake_call(method: str, path: str, body=None, params=None):
        calls.append((method, path, body))
        if method == "GET" and path == "/api/attempts/att-sbx":
            return {
                "attempt_id": "att-sbx",
                "task_id": "t-1",
                "project_id": "proj-sbx",
                "agent_id": "ag-sbx",
                "task": {"id": "t-1", "title": "Implement feature"},
                "skill_activations": [{"name": "tdd-loop", "description": "TDD", "signed_body_ref": "sha256:abc"}],
            }
        return {"ok": True, "stop": False}

    monkeypatch.setattr(reporting.api_client, "call", fake_call)
    who = dispatch_tool("identity.whoami", {}, claims=_identity())
    assert who["error"] is None
    assert who["data"]["attempt_id"] == "att-sbx"
    assert who["data"]["task"]["title"] == "Implement feature"
    assert who["data"]["skill_activations"][0]["name"] == "tdd-loop"

    prog = dispatch_tool("reporting.report_progress", {"note": "step 1", "step": 1}, claims=_identity())
    assert prog["error"] is None and prog["data"] == {"ok": True, "stop": False}

    fail = dispatch_tool("reporting.report_failure", {"reason": "unit check failed"}, claims=_identity())
    assert fail["error"] is None and fail["data"] == {"ok": True, "stop": False}
    assert ("POST", "/api/attempts/att-sbx/report", {"kind": "fail", "reason": "unit check failed"}) in calls

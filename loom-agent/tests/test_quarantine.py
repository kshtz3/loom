"""CaMeL Quarantined Explorer mode: read-only enforcement and provenance=untrusted_repo wrapping."""
import json
import re

from conftest import TOKEN
from gateway_client import GatewayClient
from loop import EXIT_DONE, AgentLoop
from mcp_client import McpClient
from prompting.actions import Action
from runtime.stop import StopFlag
from tools.permissions import PermissionDenied, Permissions
from tools.quarantine import READ_ONLY_TOOLS, UNTRUSTED_REPO_PROVENANCE, QuarantinedExplorerGuard
from tools.runner import ToolRunner


def _act(**data) -> str:
    return json.dumps(data)


def test_quarantined_guard_restricts_permissions_to_read_only():
    guard = QuarantinedExplorerGuard()
    perms = Permissions(["file_read", "file_list", "file_write", "shell", "git"])
    restricted = guard.restrict_permissions(perms)
    assert set(restricted.tool_names) == READ_ONLY_TOOLS
    restricted.check("file_read")
    restricted.check("file_list")
    for blocked in ("file_write", "shell", "git"):
        try:
            restricted.check(blocked, "status")
            raise AssertionError(f"{blocked} should have been denied")
        except PermissionDenied:
            pass


def test_quarantined_guard_blocks_write_exec_and_git_actions(make_settings):
    guard = QuarantinedExplorerGuard()
    settings = make_settings()
    runner = ToolRunner(settings, Permissions(["file_read", "file_list", "file_write", "shell", "git"]),
                        lambda: False, guard=guard)
    for action in (
        Action("file_write", {"path": "x.txt", "content": "nope"}),
        Action("shell", {"command": "echo hi"}),
        Action("git", {"args": ["status"]}),
    ):
        obs = runner.execute(action)
        assert not obs.ok and "denied" in obs.text


def test_quarantined_guard_wraps_output_with_untrusted_repo_provenance():
    guard = QuarantinedExplorerGuard()
    msg = guard.wrap_output("file_read", "repo content")
    assert msg["role"] == "user"
    assert re.search(rf'provenance="{UNTRUSTED_REPO_PROVENANCE}"', msg["content"])
    assert "repo content" in msg["content"]


def test_quarantined_explorer_loop_enforces_read_only_and_tags_provenance(make_settings, mcp, gateway, workdir):
    (workdir / "readme.txt").write_text("secret-free repo text", encoding="utf-8")
    gateway.replies += [
        _act(action="file_write", path="hacked.txt", content="bad"),
        _act(action="shell", command="echo bad"),
        _act(action="file_read", path="readme.txt"),
        _act(action="finish", success=True, summary="explored"),
    ]
    settings = make_settings(LOOM_QUARANTINED_EXPLORER="true")
    assert settings.quarantined_explorer is True
    agent = AgentLoop(
        settings,
        McpClient(settings.mcp_url, TOKEN, 5),
        GatewayClient(settings.gateway_url, TOKEN, settings.model_role, 5),
        StopFlag(),
    )
    assert agent.run() == EXIT_DONE
    assert not (workdir / "hacked.txt").exists()
    last_messages = gateway.requests[-1]["body"]["messages"]
    tool_observations = [m["content"] for m in last_messages[2:] if m["role"] == "user"]
    assert len(tool_observations) == 3
    assert all('provenance="untrusted_repo"' in obs for obs in tool_observations)
    assert "denied" in tool_observations[0]
    assert "denied" in tool_observations[1]
    assert "secret-free repo text" in tool_observations[2]

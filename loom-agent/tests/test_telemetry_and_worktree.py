"""Tests for Nemotron live reasoning/tool-call telemetry and real git worktree commits."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from conftest import TOKEN
from config import QUARANTINED_EXPLORER_MODE, Settings
from gateway_client import GatewayClient
from loop import EXIT_DONE, AgentLoop
from mcp_client import McpClient
from prompting.actions import Action
from runtime.stop import StopFlag
from tools.permissions import Permissions
from tools.runner import ToolRunner


def _act(**data) -> str:
    return json.dumps(data)


def test_nemotron_thinking_and_tool_call_telemetry(make_settings, mcp, gateway, workdir) -> None:
    """loop.py emits structured thinking and tool_call evidence from gateway reasoning and <think> tags."""
    (workdir / "app.py").write_text("print('hello')\n", encoding="utf-8")
    replies = [
        {
            "content": _act(action="file_read", path="app.py"),
            "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "finish_reason": "stop",
            "reasoning": "Inspect app.py before changing anything.",
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "latency_ms": 42.5,
        },
        {
            "content": '<think>Check {curly} thoughts safely.</think>\n' + _act(
                action="finish", success=True, summary="inspected app.py",
            ),
            "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "finish_reason": "stop",
        },
    ]

    def responder(body, headers):
        return 200, {}, replies.pop(0)

    gateway.responder = responder
    settings = make_settings()
    agent = AgentLoop(
        settings,
        McpClient(settings.mcp_url, TOKEN, 5),
        GatewayClient(settings.gateway_url, TOKEN, settings.model_role, 5),
        StopFlag(),
    )
    assert agent.run() == EXIT_DONE

    evidence = [args for name, args in mcp.tool_calls() if name == "reporting.report_evidence"]
    thinking_ev = [e for e in evidence if e["kind"] == "thinking"]
    tool_ev = [e for e in evidence if e["kind"] == "tool_call"]

    assert len(thinking_ev) == 2
    assert "Inspect app.py" in thinking_ev[0]["summary"]
    assert thinking_ev[0]["data"]["usage"] == {"prompt_tokens": 10, "completion_tokens": 5}
    assert thinking_ev[0]["data"]["latency_ms"] == 42.5
    assert "Check {curly} thoughts safely." in thinking_ev[1]["data"]["reasoning"]

    assert len(tool_ev) == 1
    assert tool_ev[0]["data"]["tool"] == "file_read"
    assert tool_ev[0]["data"]["ok"] is True


def test_quarantined_mode_from_identity_role_and_env(make_settings, mcp, gateway, workdir) -> None:
    """Quarantined explorer mode activates from LOOM_QUARANTINED_EXPLORER or identity role."""
    s = Settings.from_env({"LOOM_SESSION_TOKEN": TOKEN, "LOOM_QUARANTINED_EXPLORER": "true"})
    assert s.quarantined_explorer is True

    mcp.tools["identity.whoami"] = lambda _args: {
        "agent_id": "a1",
        "project_id": "p1",
        "attempt_id": "t1",
        "role": QUARANTINED_EXPLORER_MODE,
    }
    gateway.replies += [
        _act(action="file_write", path="nope.txt", content="x"),
        _act(action="file_list", path="."),
        _act(action="finish", success=True, summary="done"),
    ]
    settings = make_settings()
    agent = AgentLoop(
        settings,
        McpClient(settings.mcp_url, TOKEN, 5),
        GatewayClient(settings.gateway_url, TOKEN, settings.model_role, 5),
        StopFlag(),
    )
    assert agent.run() == EXIT_DONE
    assert not (workdir / "nope.txt").exists()
    tool_ev = [a for n, a in mcp.tool_calls() if n == "reporting.report_evidence" and a["kind"] == "tool_call"]
    assert len(tool_ev) == 2
    assert tool_ev[0]["data"]["ok"] is False
    assert tool_ev[1]["data"]["ok"] is True and tool_ev[1]["data"]["tool"] == "file_list"


def test_git_worktree_add_commit_and_snapshot(tmp_path: Path, make_settings) -> None:
    """gitops.py and runner.py handle a real git worktree (.git file) and commit cleanly."""
    origin = tmp_path / "origin_repo"
    origin.mkdir()
    subprocess.run(["git", "init"], cwd=origin, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=origin, check=True)
    subprocess.run(["git", "config", "user.email", "test@loom.invalid"], cwd=origin, check=True)
    (origin / "base.txt").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "add", "base.txt"], cwd=origin, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=origin, check=True, capture_output=True)

    work = tmp_path / "wt_work"
    subprocess.run(["git", "worktree", "add", "-b", "task-branch", str(work)], cwd=origin, check=True, capture_output=True)
    assert (work / ".git").is_file()

    settings = make_settings(LOOM_WORKDIR=str(work))
    runner = ToolRunner(settings, Permissions(["file_write", "git"]), lambda: False)
    assert runner.execute(Action("file_write", {"path": "feature.txt", "content": "ok\n"})).ok
    assert runner.execute(Action("git", {"args": ["add", "feature.txt"]})).ok
    commit_obs = runner.execute(Action("git", {"args": ["commit", "-m", "feat: worktree commit"]}))
    assert commit_obs.ok, commit_obs.text

    log_obs = runner.execute(Action("git", {"args": ["log", "-1", "--oneline"]}))
    assert log_obs.ok and "feat: worktree commit" in log_obs.text
    snap = runner.snapshot()
    assert "status" in snap and snap["status"].strip() in ("", "exit code 0")
    assert "diff_stat" in snap and snap["diff_stat"].strip() in ("", "exit code 0")

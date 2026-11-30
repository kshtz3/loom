"""Tool execution inside the worktree: files, shell, git, scrubbed environment, timeouts and stop."""
import threading
import time

import pytest

from prompting.actions import Action
from runtime.stop import StopRequested
from tools.permissions import Permissions
from tools.runner import ToolRunner

ALL = ["shell", "file_read", "file_list", "file_write", "git"]


@pytest.fixture
def runner(make_settings):
    def build(tools=ALL, stop=lambda: False, **overrides):
        return ToolRunner(make_settings(**overrides), Permissions(tools), stop)
    return build


def run(tool_runner, name, **args):
    return tool_runner.execute(Action(name, args))


def test_file_write_read_and_list(runner, workdir):
    tool = runner()
    assert run(tool, "file_write", path="src/a.txt", content="hi").ok
    assert (workdir / "src" / "a.txt").read_text(encoding="utf-8") == "hi"
    assert run(tool, "file_read", path="src/a.txt").text == "hi"
    listing = run(tool, "file_list", path=".").text
    assert "hello.txt" in listing and "src/" in listing and ".git" not in listing.split()
    assert not run(tool, "file_read", path="src").ok
    assert not run(tool, "file_list", path="hello.txt").ok
    assert run(tool, "file_list", path="src").ok


def test_read_is_truncated_at_the_limit(runner, workdir):
    (workdir / "big.txt").write_text("x" * 1000, encoding="utf-8")
    result = run(runner(LOOM_AGENT_OUTPUT_LIMIT="256"), "file_read", path="big.txt")
    assert "file continues" in result.text and result.text.count("x") == 256


@pytest.mark.parametrize("path", ["../escape.txt", "/etc/passwd", "a/../../b"])
def test_paths_outside_the_worktree_are_denied(runner, path):
    for name, args in (("file_read", {"path": path}), ("file_write", {"path": path, "content": "x"})):
        result = run(runner(), name, **args)
        assert not result.ok and result.text.startswith("denied")


def test_write_inside_git_dir_and_root_are_refused(runner):
    assert run(runner(), "file_write", path=".git/hooks/pre-commit", content="x").text.startswith("denied")
    assert not run(runner(), "file_write", path=".", content="x").ok
    assert not run(runner(), "file_write", path="hello.txt", content="x" * 2_100_000).ok


def test_denied_tool_is_reported_not_run(runner, workdir):
    tool = runner(tools=["file_read"])
    for name, args in (("shell", {"command": "touch made"}), ("file_write", {"path": "n", "content": "x"}),
                       ("git", {"args": ["status"]}), ("file_list", {})):
        result = run(tool, name, **args)
        assert not result.ok and result.text.startswith("denied")
    assert not (workdir / "made").exists() and not (workdir / "n").exists()


def test_shell_runs_in_the_worktree_without_secrets(runner, workdir, monkeypatch):
    monkeypatch.setenv("LOOM_SESSION_TOKEN", "leak-me")
    result = run(runner(), "shell", command="env")
    assert result.ok and "leak-me" not in result.text and "LOOM_" not in result.text
    assert run(runner(), "shell", command="pwd").text.strip().endswith(str(workdir))


def test_shell_argument_scoped_permission(runner):
    tool = runner(tools=["shell(echo)"])
    assert run(tool, "shell", command="echo hi").ok
    assert run(tool, "shell", command="ls").text.startswith("denied")


def test_shell_rejections(runner):
    tool = runner()
    assert run(tool, "shell", command="cat /etc/passwd").text.startswith("denied")
    assert run(tool, "shell", command="ls ../..").text.startswith("denied")
    assert run(tool, "shell", command="/bin/ls").text.startswith("denied")
    assert "git action" in run(tool, "shell", command="git status").text
    assert "git action" in run(tool, "shell", command="/usr/bin/git status").text
    assert run(tool, "shell", command="echo 'unterminated").text.startswith("error")
    assert run(tool, "shell", command="definitely-not-a-program").text.startswith("error")


def test_failing_command_reports_exit_code(runner):
    result = run(runner(), "shell", command="ls no-such-file")
    assert not result.ok and "exit code" in result.text


def test_command_timeout_kills_the_process(runner):
    started = time.monotonic()
    result = run(runner(LOOM_AGENT_COMMAND_TIMEOUT="1"), "shell", command="sleep 30")
    assert not result.ok and "timed out" in result.text and time.monotonic() - started < 10


def test_stop_flag_kills_a_running_command(runner):
    flag = threading.Event()
    tool = runner(stop=flag.is_set)
    threading.Timer(0.5, flag.set).start()
    started = time.monotonic()
    with pytest.raises(StopRequested):
        run(tool, "shell", command="sleep 30")
    assert time.monotonic() - started < 10


def test_large_output_is_bounded(runner):
    result = run(runner(LOOM_AGENT_OUTPUT_LIMIT="256"), "shell", command="seq 1 100000")
    assert result.ok and len(result.text) < 3000 and "truncated" in result.text


def test_git_status_add_commit_and_log(runner, workdir):
    tool = runner()
    (workdir / "new.txt").write_text("n", encoding="utf-8")
    assert "new.txt" in run(tool, "git", args=["status", "--short"]).text
    assert run(tool, "git", args=["add", "new.txt"]).ok
    assert run(tool, "git", args=["commit", "-m", "add new"]).ok
    assert "add new" in run(tool, "git", args=["log", "--oneline"]).text


@pytest.mark.parametrize("args", [
    ["push", "origin", "main"], ["config", "user.name", "x"], ["-C", "/", "status"], ["commit", "--amend"],
    ["branch", "-D", "main"], ["diff", "--output=/tmp/x"], ["add", "-f", "x"], ["remote", "add", "o", "u"],
])
def test_dangerous_git_calls_are_refused(runner, args):
    result = run(runner(), "git", args=args)
    assert not result.ok and result.text.split(":")[0] in ("error", "denied")


def test_git_hooks_do_not_run(runner, workdir):
    hook = workdir / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\ntouch hook-ran\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    (workdir / "h.txt").write_text("h", encoding="utf-8")
    tool = runner()
    run(tool, "git", args=["add", "h.txt"])
    assert run(tool, "git", args=["commit", "-m", "h"]).ok
    assert not (workdir / "hook-ran").exists()


def test_git_permission_by_subcommand(runner):
    tool = runner(tools=["git(status)"])
    assert run(tool, "git", args=["status"]).ok
    assert run(tool, "git", args=["log"]).text.startswith("denied")


def test_snapshot_reports_worktree_state(runner, workdir):
    (workdir / "x.txt").write_text("x", encoding="utf-8")
    assert "x.txt" in runner().snapshot()["status"]


def test_unknown_action_is_an_error(runner):
    assert run(runner(), "mystery").text.startswith("error")

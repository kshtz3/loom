"""Runner guards: no branch switching and no recursive remove inside a worktree (task 8.34)."""
import pytest

from prompting.actions import Action
from tools.files import ToolError
from tools.guards import check_argv
from tools.permissions import Permissions
from tools.runner import ToolRunner


@pytest.mark.parametrize("argv", [
    ["git", "checkout", "main"],
    ["git", "switch", "-c", "x"],
    ["git", "-C", ".", "checkout", "main"],
    ["env", "git", "checkout", "main"],
    ["/usr/bin/git", "switch", "main"],
    ["rm", "-rf", "."],
    ["rm", "-r", "src"],
    ["rm", "-fR", "src"],
    ["rm", "--recursive", "src"],
    ["nice", "rm", "-rf", "x"],
])
def test_blocked_commands(argv):
    with pytest.raises(ToolError):
        check_argv(argv)


@pytest.mark.parametrize("argv", [
    ["git", "status"],
    ["git", "-C", ".", "diff"],
    ["git", "add", "a.txt"],
    ["rm", "a.txt"],
    ["rm", "-f", "a.txt"],
    ["ls", "-la"],
    ["python", "-m", "pytest", "-r", "a"],
])
def test_allowed_commands(argv):
    check_argv(argv)


def test_runner_refuses_checkout_switch_and_rm_rf(make_settings, workdir):
    runner = ToolRunner(make_settings(), Permissions(["shell", "git"]), lambda: False)
    for action in (Action("git", {"args": ["checkout", "main"]}), Action("git", {"args": ["switch", "main"]}),
                   Action("shell", {"command": "rm -rf ."}), Action("shell", {"command": "env git checkout x"})):
        assert runner.execute(action).ok is False
    assert (workdir / "hello.txt").exists()

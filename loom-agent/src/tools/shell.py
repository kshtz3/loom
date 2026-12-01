"""Shell action: one command line parsed into argv and run without a shell, inside the worktree."""
from __future__ import annotations

import shlex
from collections.abc import Callable
from pathlib import PurePosixPath

from config import Settings
from tools.files import ToolError
from tools.guards import check_argv
from tools.permissions import Permissions
from tools.process import run_argv
from tools.workspace import Workspace


def parse_command(command: str) -> list[str]:
    try:
        argv = shlex.split(command)
    except ValueError as err:
        raise ToolError(f"cannot parse command: {err}") from None
    if not argv:
        raise ToolError("command is empty")
    return argv


def run_shell(command: str, settings: Settings, workspace: Workspace, permissions: Permissions,
              should_stop: Callable[[], bool]) -> tuple[bool, str]:
    """Return (ok, text). Permission and scope are checked before anything starts."""
    argv = parse_command(command)
    program = argv[0]
    check_argv(argv)
    if PurePosixPath(program).name == "git":
        raise ToolError("use the git action for git")
    permissions.check("shell", program)
    if "/" in program:
        argv[0] = str(workspace.resolve(program))
    for arg in argv[1:]:
        workspace.check_argument(arg)
    result = run_argv(argv, str(workspace.root), settings.child_env(), settings.command_timeout,
                      settings.output_limit, should_stop)
    return format_result(result.code, result.output, result.timed_out, settings.command_timeout)


def format_result(code: int, output: str, timed_out: bool, timeout: float) -> tuple[bool, str]:
    if timed_out:
        return False, f"timed out after {timeout:g}s\n{output}"
    return code == 0, f"exit code {code}\n{output}"

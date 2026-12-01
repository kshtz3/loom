"""Git action: a fixed set of local subcommands. No network, no history rewrite, no configuration."""
from __future__ import annotations

from collections.abc import Callable

from config import Settings
from tools.files import ToolError
from tools.guards import check_argv
from tools.permissions import Permissions
from tools.process import run_argv
from tools.shell import format_result
from tools.workspace import Workspace

ALLOWED_SUBCOMMANDS = frozenset({"status", "diff", "log", "show", "add", "commit", "branch",
                                 "restore", "rev-parse", "ls-files"})
FORBIDDEN_OPTIONS = ("--force", "-f", "--hard", "--exec", "--upload-pack", "--receive-pack",
                     "--git-dir", "--work-tree", "--amend", "--force-with-lease", "-D")


def git_env(settings: Settings, workspace: Workspace) -> dict[str, str]:
    """Hooks, fsmonitor and pagers are off, and the worktree is the only safe directory."""
    env = settings.child_env()
    config = (("core.hooksPath", "/dev/null"), ("core.fsmonitor", "false"),
              ("safe.directory", str(workspace.root)))
    env["GIT_CONFIG_COUNT"] = str(len(config))
    for index, (key, value) in enumerate(config):
        env[f"GIT_CONFIG_KEY_{index}"] = key
        env[f"GIT_CONFIG_VALUE_{index}"] = value
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_PAGER="cat", GIT_EDITOR="true",
               GIT_AUTHOR_NAME=settings.git_author_name, GIT_COMMITTER_NAME=settings.git_author_name,
               GIT_AUTHOR_EMAIL=settings.git_author_email, GIT_COMMITTER_EMAIL=settings.git_author_email)
    return env


def check_git_args(args: list[str], workspace: Workspace) -> None:
    if args[0] not in ALLOWED_SUBCOMMANDS:
        raise ToolError(f"git {args[0][:40]} is not available; use one of {', '.join(sorted(ALLOWED_SUBCOMMANDS))}")
    for arg in args[1:]:
        if arg.split("=", 1)[0] in FORBIDDEN_OPTIONS:
            raise ToolError(f"git option {arg.split('=', 1)[0]} is not allowed")
        workspace.check_argument(arg)


def run_git(args: list[str], settings: Settings, workspace: Workspace,
            should_stop: Callable[[], bool]) -> tuple[bool, str]:
    result = run_argv(["git", *args], str(workspace.root), git_env(settings, workspace),
                      settings.command_timeout, settings.output_limit, should_stop)
    return format_result(result.code, result.output, result.timed_out, settings.command_timeout)


def run_git_action(args: list[str], settings: Settings, workspace: Workspace, permissions: Permissions,
                   should_stop: Callable[[], bool]) -> tuple[bool, str]:
    permissions.check("git", args[0])
    check_argv(["git", *args])
    check_git_args(args, workspace)
    return run_git(args, settings, workspace, should_stop)

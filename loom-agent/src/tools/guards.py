"""Runner guards for commands inside a worktree (task 8.34).

A worktree is bound to its task branch and shared git metadata, so the runner refuses commands that
move it to another branch or delete trees recursively. The check looks at every token, so wrappers such
as `env git checkout x` or `nice rm -rf .` are caught as well as the direct forms.
"""
from __future__ import annotations

from pathlib import PurePosixPath

from tools.files import ToolError

BRANCH_MOVING_SUBCOMMANDS = frozenset({"checkout", "switch"})
RECURSIVE_LONG_OPTIONS = frozenset({"--recursive"})


def _name(token: str) -> str:
    return PurePosixPath(token.replace("\\", "/")).name


def _recursive_flag(token: str) -> bool:
    if token in RECURSIVE_LONG_OPTIONS:
        return True
    return token.startswith("-") and not token.startswith("--") and ("r" in token[1:] or "R" in token[1:])


def _git_subcommand(tokens: list[str]) -> str:
    """The first token after `git` that is not an option or an option value of -C, -c or --git-dir."""
    skip_next = False
    for token in tokens:
        if skip_next:
            skip_next = False
        elif token in ("-C", "-c", "--git-dir", "--work-tree", "--namespace"):
            skip_next = True
        elif not token.startswith("-"):
            return token
    return ""


def check_argv(argv: list[str]) -> None:
    """Raise ToolError for a branch switch or a recursive remove anywhere in the command."""
    for index, token in enumerate(argv):
        program = _name(token)
        rest = argv[index + 1:]
        if program == "git" and _git_subcommand(rest) in BRANCH_MOVING_SUBCOMMANDS:
            raise ToolError("git checkout and git switch are not allowed inside a worktree")
        if program == "rm" and any(_recursive_flag(arg) for arg in rest):
            raise ToolError("recursive remove (rm -r, rm -rf) is not allowed inside a worktree")

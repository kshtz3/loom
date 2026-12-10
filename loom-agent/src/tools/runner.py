"""Run one parsed action under the permission set. Every failure becomes an observation, never a crash."""
from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from config import Settings
from prompting.actions import Action
from tools.files import ToolError, list_dir, read_file, write_file
from tools.gitops import has_local_git_repo, run_git, run_git_action
from tools.permissions import PermissionDenied, Permissions
from tools.quarantine import QuarantinedExplorerGuard
from tools.shell import run_shell
from tools.workspace import OutsideWorkspace, Workspace


@dataclass(frozen=True)
class Observation:
    ok: bool
    text: str


class ToolRunner:
    def __init__(self, settings: Settings, permissions: Permissions, should_stop: Callable[[], bool],
                 guard: QuarantinedExplorerGuard | None = None) -> None:
        self.settings = settings
        self.permissions = permissions
        self.workspace = Workspace(settings.workdir)
        self._should_stop = should_stop
        self._guard = guard

    def execute(self, action: Action) -> Observation:
        try:
            return Observation(*self._run(action))
        except PermissionDenied as err:
            return Observation(False, f"denied: {err}")
        except OutsideWorkspace as err:
            return Observation(False, f"denied: {err}")
        except (ToolError, OSError) as err:
            return Observation(False, f"error: {err}")

    def _run(self, action: Action) -> tuple[bool, str]:
        if self._guard is not None:
            self._guard.check_action(action)
        args, limit = action.args, self.settings.output_limit
        if action.name == "shell":
            return run_shell(args["command"], self.settings, self.workspace, self.permissions, self._should_stop)
        if action.name == "git":
            return run_git_action(args["args"], self.settings, self.workspace, self.permissions, self._should_stop)
        if action.name == "file_read":
            self.permissions.check("file_read")
            return True, read_file(self.workspace, args["path"], limit)
        if action.name == "file_list":
            self.permissions.check("file_list")
            return True, list_dir(self.workspace, str(args.get("path", ".")))
        if action.name == "file_write":
            self.permissions.check("file_write")
            return True, write_file(self.workspace, args["path"], args["content"])
        raise ToolError(f"unknown action {action.name}")

    def snapshot(self) -> dict[str, str]:
        """Evidence of the worktree state. Read-only git calls the harness itself makes, not the model."""
        if not has_local_git_repo(self.workspace):
            return {"git_available": "false", "files": "\n".join(_list_workspace_files(self.workspace.root, limit=50))}
        status = run_git(["status", "--short"], self.settings, self.workspace, self._should_stop)[1]
        stat = run_git(["diff", "--stat", "HEAD"], self.settings, self.workspace, self._should_stop)[1]
        return {"status": status, "diff_stat": stat}


def _list_workspace_files(root: Path, limit: int = 50) -> list[str]:
    files: list[str] = []
    for current, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name != ".git")
        current_path = Path(current)
        for name in sorted(filenames):
            if current_path == root and name == ".git":
                continue
            files.append((current_path / name).relative_to(root).as_posix())
            if len(files) >= limit:
                return files
    return files

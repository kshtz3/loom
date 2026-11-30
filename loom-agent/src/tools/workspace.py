"""Confinement to the mounted worktree. Paths are resolved through symlinks before they are trusted."""
from __future__ import annotations

from pathlib import Path


class OutsideWorkspace(Exception):
    """A path or argument points outside the worktree."""


class Workspace:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def resolve(self, raw: str) -> Path:
        """Resolve a relative or absolute path and require that it lies inside the root."""
        if "\x00" in raw:
            raise OutsideWorkspace("path contains a NUL byte")
        candidate = Path(raw)
        full = candidate if candidate.is_absolute() else self.root / candidate
        resolved = full.resolve()
        if resolved != self.root and self.root not in resolved.parents:
            raise OutsideWorkspace(f"path {raw!r} is outside {self.root}")
        return resolved

    def in_git_dir(self, path: Path) -> bool:
        relative = path.relative_to(self.root)
        return bool(relative.parts) and relative.parts[0] == ".git"

    def check_argument(self, arg: str) -> None:
        """Reject a command argument that names a location outside the worktree."""
        value = arg.partition("=")[2] if arg.startswith("-") and "=" in arg else arg
        if not value or value.startswith("-"):
            return
        if value.startswith("~"):
            raise OutsideWorkspace(f"argument {arg!r} names a home directory")
        if value.startswith("/") or ".." in Path(value).parts:
            self.resolve(value)

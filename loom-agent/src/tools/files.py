"""File actions inside the worktree: read, list and write. Writes never touch `.git`."""
from __future__ import annotations

from tools.workspace import OutsideWorkspace, Workspace

MAX_WRITE_BYTES = 2_000_000
MAX_LIST_ENTRIES = 500


class ToolError(Exception):
    """A tool could not do what was asked. The message is safe to show the model."""


def read_file(workspace: Workspace, raw_path: str, limit: int) -> str:
    path = workspace.resolve(raw_path)
    if not path.is_file():
        raise ToolError(f"{raw_path} is not a file")
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    text = data[:limit].decode("utf-8", "replace")
    return text + ("\n[... file continues ...]" if len(data) > limit else "")


def list_dir(workspace: Workspace, raw_path: str) -> str:
    path = workspace.resolve(raw_path or ".")
    if not path.is_dir():
        raise ToolError(f"{raw_path} is not a directory")
    names = sorted(entry.name + ("/" if entry.is_dir() else "") for entry in path.iterdir() if entry.name != ".git")
    shown = names[:MAX_LIST_ENTRIES]
    extra = f"\n[... {len(names) - len(shown)} more entries ...]" if len(names) > len(shown) else ""
    return "\n".join(shown) + extra if shown else "(empty directory)"


def write_file(workspace: Workspace, raw_path: str, content: str) -> str:
    path = workspace.resolve(raw_path)
    if path == workspace.root:
        raise ToolError("cannot write to the worktree root")
    if workspace.in_git_dir(path):
        raise OutsideWorkspace("writing inside .git is not allowed")
    data = content.encode("utf-8")
    if len(data) > MAX_WRITE_BYTES:
        raise ToolError(f"content is larger than {MAX_WRITE_BYTES} bytes")
    if path.is_dir():
        raise ToolError(f"{raw_path} is a directory")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return f"wrote {len(data)} bytes to {path.relative_to(workspace.root).as_posix()}"

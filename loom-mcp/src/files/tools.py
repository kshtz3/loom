"""MCP tool definitions and worktree path containment for the files group."""
from pathlib import Path, PureWindowsPath
from typing import Any

import config
from lib.errors import ValidationFailed
from lib.spec import ToolSpec
from loom_common.errors import NotFoundError

MAX_PATH_LENGTH = 1024
DOCKER_SOCKET_NAMES = frozenset({"docker.sock", "docker_engine", "podman.sock", "containerd.sock"})

_worktree_roots: dict[str, Path] = {}


def set_worktree_root(project_id: str, worktree_root: Path | str) -> None:
    """Register an explicit worktree root override for a project (used in tests or local runners)."""
    _worktree_roots[project_id] = Path(worktree_root).resolve()


def clear_worktree_roots() -> None:
    """Clear registered worktree root overrides."""
    _worktree_roots.clear()


def resolve_worktree_root(project_id: str) -> Path:
    """Resolve the worktree root directory for a project."""
    if project_id in _worktree_roots:
        return _worktree_roots[project_id]
    return (Path(config.WORKSPACES_ROOT) / project_id).resolve()


def _segments(raw: str) -> list[str]:
    return [part for part in raw.replace("\\", "/").split("/") if part]


def _is_within(path: Path, base: Path) -> bool:
    return path == base or base in path.parents


def validate_worktree_path(worktree_root: Path | str, rel_path: str) -> Path:
    """Validate and resolve rel_path strictly within worktree_root.

    Rejects empty strings, control characters, '..' traversal, absolute paths outside
    worktree_root, symlinks resolving outside worktree_root, '.git' paths, and Docker sockets.
    """
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise ValidationFailed("path must be a non-empty string", field="path")
    if len(rel_path) > MAX_PATH_LENGTH or "\x00" in rel_path or any(ord(c) < 32 for c in rel_path):
        raise ValidationFailed("path contains control characters or is too long", field="path")
    if ".." in _segments(rel_path):
        raise ValidationFailed("path must not contain parent traversal", field="path")
    if PureWindowsPath(rel_path).drive and not Path(rel_path).is_absolute():
        raise ValidationFailed("path must not name a drive or network share", field="path")

    root = Path(worktree_root).resolve()
    raw_path = Path(rel_path)
    candidate = (raw_path if raw_path.is_absolute() else root / raw_path).resolve()

    if not _is_within(candidate, root):
        raise ValidationFailed("path must resolve inside the worktree root", field="path")

    rel_parts = candidate.relative_to(root).parts
    if any(part.lower() == ".git" for part in (*_segments(rel_path), *rel_parts)):
        raise ValidationFailed("access to .git is forbidden", field="path")
    if any(part.lower() in DOCKER_SOCKET_NAMES for part in candidate.parts):
        raise ValidationFailed("access to Docker socket is forbidden", field="path")

    return candidate


def _read_file(project_id: str, path: str, start_line: int = 1, end_line: int = 200) -> Any:
    """Read a line range from a file inside the project workspace."""
    if start_line < 1:
        raise ValidationFailed("start_line must be >= 1", field="start_line")
    if end_line < start_line:
        raise ValidationFailed("end_line must be >= start_line", field="end_line")
    root = resolve_worktree_root(project_id)
    target = validate_worktree_path(root, path)
    if not target.exists() or not target.is_file():
        raise NotFoundError(f"File not found: {path}", field="path")
    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    selected = lines[start_line - 1 : end_line]
    return {
        "path": path,
        "start_line": start_line,
        "end_line": min(end_line, len(lines)),
        "total_lines": len(lines),
        "content": "\n".join(selected),
    }


def _list_files(project_id: str, directory: str = ".") -> Any:
    """List files inside a project workspace directory."""
    root = resolve_worktree_root(project_id)
    target = validate_worktree_path(root, directory)
    if not target.exists() or not target.is_dir():
        raise NotFoundError(f"Directory not found: {directory}", field="directory")
    entries = [
        {"name": entry.name, "type": "dir" if entry.is_dir() else "file"}
        for entry in sorted(target.iterdir(), key=lambda p: p.name)
        if entry.name.lower() != ".git"
    ]
    return {"directory": directory, "entries": entries}


def _write_file(project_id: str, path: str, content: str) -> Any:
    """Write content to a file inside the project workspace."""
    if not isinstance(content, str):
        raise ValidationFailed("content must be a string", field="content")
    root = resolve_worktree_root(project_id)
    target = validate_worktree_path(root, path)
    if target == root:
        raise ValidationFailed("cannot overwrite the worktree root directory", field="path")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return {"path": path, "bytes_written": len(content.encode("utf-8"))}


GROUP_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="read_file",
        group="files",
        description="Read a line range from a file contained in the caller's project workspace.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "path": {"type": "string", "description": "Relative file path inside workspace."},
                "start_line": {"type": "integer", "minimum": 1, "default": 1},
                "end_line": {"type": "integer", "minimum": 1, "default": 200},
            },
            "required": ["project_id", "path"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_read_file,
    ),
    ToolSpec(
        name="list_files",
        group="files",
        description="List entries in a directory within the caller's project workspace.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "directory": {"type": "string", "default": ".", "description": "Relative directory path."},
            },
            "required": ["project_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_list_files,
    ),
    ToolSpec(
        name="write_file",
        group="files",
        description="Write or update a file inside the caller's project workspace.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "path": {"type": "string", "description": "Relative file path inside workspace."},
                "content": {"type": "string", "description": "Full file content to write."},
            },
            "required": ["project_id", "path", "content"],
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_write_file,
    ),
)

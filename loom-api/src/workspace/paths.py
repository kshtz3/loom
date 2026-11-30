"""Workspace path validation (BR-WS-002, D-08).

`validate_path` is a pure decision over its arguments and the current symlink layout: the same
input yields the same accept or reject result on every call (Property 1). It never creates,
reads or writes a file. A path is accepted only when, after symlinks resolve, it lies strictly
inside the Loom workspace root and, when a project root is given, inside that project's own root.
"""
from collections.abc import Iterable
from pathlib import Path, PureWindowsPath

from lib.exceptions import ValidationFailed

FIELD = "path"
MAX_PATH_LENGTH = 1024
DOCKER_SOCKET_NAMES = frozenset({"docker.sock", "docker_engine", "podman.sock", "containerd.sock"})


def _reject(message: str) -> ValidationFailed:
    return ValidationFailed(message, field=FIELD)


def _segments(raw: str) -> list[str]:
    return [part for part in raw.replace("\\", "/").split("/") if part]


def _check_syntax(raw: object) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise _reject("path must be a non-empty string")
    if len(raw) > MAX_PATH_LENGTH or "\x00" in raw or any(ord(c) < 32 for c in raw):
        raise _reject("path contains control characters or is too long")
    if ".." in _segments(raw):
        raise _reject("path must not contain a parent traversal segment")
    return raw


def _is_within(path: Path, base: Path) -> bool:
    return path == base or base in path.parents


def _resolve(raw: str, base: Path) -> Path:
    if PureWindowsPath(raw).drive and not Path(raw).is_absolute():
        raise _reject("path must not name a drive or network share")
    path = Path(raw)
    return (path if path.is_absolute() else base / path).resolve()


def _refuse_dangerous(path: Path, home: Path | None) -> None:
    if path.parent == path:
        raise _reject("the host root cannot be used")
    if any(part.lower() in DOCKER_SOCKET_NAMES for part in path.parts):
        raise _reject("the Docker socket cannot be used")
    if home is not None:
        resolved_home = home.resolve()
        if _is_within(resolved_home, path):
            raise _reject("the home directory cannot be used")


def validate_path(raw: str, *, root: Path | str, project_root: Path | str | None = None,
                  other_project_roots: Iterable[Path | str] = (), home: Path | str | None = None) -> Path:
    """Return the resolved path when it is allowed, else raise ValidationFailed (field `path`).

    Relative inputs are taken relative to `project_root` when given, otherwise to `root`.
    """
    _check_syntax(raw)
    workspace = Path(root).resolve()
    own = Path(project_root).resolve() if project_root is not None else None
    path = _resolve(raw, own or workspace)
    _refuse_dangerous(path, Path(home) if home is not None else Path.home())
    if path == workspace or not _is_within(path, workspace):
        raise _reject("path must resolve inside the Loom workspace root")
    if own is not None and not _is_within(path, own):
        raise _reject("path must resolve inside the project's own directory")
    for other in other_project_roots:
        if _is_within(path, Path(other).resolve()) and (own is None or Path(other).resolve() != own):
            raise _reject("path belongs to another project")
    return path


def is_valid_path(raw: str, **kwargs: object) -> bool:
    """Boolean form of `validate_path`, used by the idempotence property."""
    try:
        validate_path(raw, **kwargs)  # type: ignore[arg-type]
    except ValidationFailed:
        return False
    return True


def safe_relative(base: Path | str, raw: str) -> Path:
    """Resolve `raw` inside `base` and return its relative path, or raise ValidationFailed."""
    _check_syntax(raw)
    base_resolved = Path(base).resolve()
    resolved = _resolve(raw, base_resolved)
    _refuse_dangerous(resolved, Path.home())
    if not _is_within(resolved, base_resolved):
        raise _reject("path must resolve inside the project worktree")
    return resolved.relative_to(base_resolved)

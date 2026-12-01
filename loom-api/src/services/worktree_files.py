"""Read-only access to a project worktree: root resolution, safe paths, text search and test discovery."""
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from lib.exceptions import NotFoundError, ValidationFailed
from models.project import Project
from workspace import paths, worktrees

MAX_READ_BYTES = 1_000_000
MAX_MATCHES = 200
MAX_SCANNED_FILES = 5000
MAX_QUERY = 200
SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv", "dist", ".pytest_cache", ".hypothesis"})
PY_TEST = re.compile(r"^(test_.+|.+_test)\.py$")
JS_TEST = re.compile(r"^.+\.(test|spec)\.(js|jsx|ts|tsx|mjs)$")
PY_CASE = re.compile(r"^\s*(?:async\s+)?def\s+test_\w+", re.MULTILINE)
JS_CASE = re.compile(r"^\s*(?:it|test)(?:\.\w+)?\s*\(", re.MULTILINE)


def resolve_root(db: Session, project_id: str, task_id: str | None = None) -> Path:
    """The project root, or the task's worktree when it exists on disk."""
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"project {project_id} not found")
    root = Path(project.root_path).resolve()
    if task_id:
        tree = root / worktrees.WORKTREES_DIRNAME / task_id
        if tree.is_dir():
            return tree.resolve()
    if not root.is_dir():
        raise NotFoundError(f"project worktree {root} not found on disk")
    return root


def resolve_target(base: Path, raw_path: str) -> tuple[Path, Path]:
    """The validated relative path and the absolute target, both inside `base`."""
    rel = paths.safe_relative(base, raw_path)
    target = (base / rel).resolve()
    if target != base and base not in target.parents:
        raise ValidationFailed("path must resolve inside the project worktree", field="path")
    return rel, target


def _walk(start: Path, base: Path) -> list[Path]:
    """Regular files below `start` in a stable order, skipping vendored and cache folders and symlinks."""
    found: list[Path] = []
    stack = [start]
    while stack and len(found) < MAX_SCANNED_FILES:
        current = stack.pop()
        for child in sorted(current.iterdir(), key=lambda p: p.name, reverse=True):
            if child.is_symlink() or child.name in SKIP_DIRS:
                continue
            if child.is_dir():
                stack.append(child)
            elif child.is_file() and base in child.resolve().parents:
                found.append(child)
    return sorted(found)


def _read_text(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_READ_BYTES:
            return None
        raw = path.read_bytes()
    except OSError:
        return None
    return None if b"\x00" in raw else raw.decode("utf-8", errors="replace")


def search(db: Session, project_id: str, query: str, path: str = ".", task_id: str | None = None) -> dict[str, Any]:
    """Case-insensitive substring search over text files below `path`."""
    needle = query.strip()
    if not needle or len(needle) > MAX_QUERY:
        raise ValidationFailed(f"q must hold 1 to {MAX_QUERY} characters", field="q")
    base = resolve_root(db, project_id, task_id)
    rel, start = resolve_target(base, path.strip() or ".")
    if not start.is_dir():
        raise NotFoundError(f"directory {rel} not found")
    lowered, matches, truncated = needle.lower(), [], False
    for file in _walk(start, base):
        text = _read_text(file)
        for number, line in enumerate((text or "").splitlines(), 1):
            if lowered in line.lower():
                matches.append({"path": file.relative_to(base).as_posix(), "line": number, "text": line.strip()[:240]})
                truncated = len(matches) >= MAX_MATCHES
            if truncated:
                break
        if truncated:
            break
    return {"project_id": project_id, "query": needle, "path": rel.as_posix(), "matches": matches,
            "truncated": truncated}


def _framework(name: str) -> str | None:
    if PY_TEST.match(name):
        return "pytest"
    return "vitest" if JS_TEST.match(name) else None


def _case_count(file: Path, framework: str) -> int:
    text = _read_text(file) or ""
    return len((PY_CASE if framework == "pytest" else JS_CASE).findall(text))


def discover_tests(db: Session, project_id: str, path: str = ".", task_id: str | None = None) -> dict[str, Any]:
    """Test files below `path` with their framework and an approximate case count."""
    base = resolve_root(db, project_id, task_id)
    rel, start = resolve_target(base, path.strip() or ".")
    if not start.is_dir():
        raise NotFoundError(f"directory {rel} not found")
    files = []
    for file in _walk(start, base):
        framework = _framework(file.name)
        if framework:
            files.append({"path": file.relative_to(base).as_posix(), "framework": framework,
                          "cases": _case_count(file, framework)})
    return {"project_id": project_id, "path": rel.as_posix(), "files": files,
            "frameworks": sorted({f["framework"] for f in files}), "total_cases": sum(f["cases"] for f in files)}

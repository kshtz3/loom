"""Project worktree file browser, Atlas RepoMap indexer, and viewer scoped via workspace.paths."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import redis
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from knowledge import ast_indexer
from lib.db import get_db
from lib.exceptions import NotFoundError, ValidationFailed
from lib.leases import default_store
from services import audit, events, worktree_files

router = APIRouter(prefix="/api/projects/{project_id}/files", tags=["files"])
logger = logging.getLogger(__name__)
MAX_READ_BYTES = worktree_files.MAX_READ_BYTES
ATLAS_CACHE_PREFIX = "loom:atlas:map:"
ATLAS_CACHE_TTL_SECONDS = 300
TS_EXTS = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"})
_TS_SYMBOL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("function", re.compile(r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)")),
    ("class", re.compile(r"^\s*(?:export\s+(?:default\s+)?)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)")),
    ("interface", re.compile(r"^\s*(?:export\s+)?interface\s+([A-Za-z_$][\w$]*)")),
    ("type", re.compile(r"^\s*(?:export\s+)?type\s+([A-Za-z_$][\w$]*)\s*=")),
    ("enum", re.compile(r"^\s*(?:export\s+)?(?:const\s+)?enum\s+([A-Za-z_$][\w$]*)")),
    ("const", re.compile(r"^\s*export\s+(?:const|let|var)\s+([A-Za-z_$][\w$]*)")),
)


class WriteFileIn(BaseModel):
    path: str = Field(min_length=1, max_length=1024)
    content: str
    task_id: str | None = Field(default=None, max_length=32)


class FileEntryOut(BaseModel):
    name: str
    path: str
    is_dir: bool
    size: int | None = None


class FileListOut(BaseModel):
    project_id: str
    path: str
    entries: list[FileEntryOut]


class FileSearchMatchOut(BaseModel):
    path: str
    line: int
    text: str


class FileSearchOut(BaseModel):
    project_id: str
    query: str
    path: str
    matches: list[FileSearchMatchOut]
    truncated: bool


class FileContentOut(BaseModel):
    project_id: str
    path: str
    size: int
    content: str


class FileWriteOut(BaseModel):
    project_id: str
    path: str
    size: int


class FileMapEntryOut(BaseModel):
    path: str
    name: str
    ext: str
    size: int


class SymbolIndexEntryOut(BaseModel):
    symbol: str
    name: str
    kind: str
    file_path: str
    lineno: int


class FileMapOut(BaseModel):
    """Fast indexed file tree, Python/TS symbol index, and Valkey cache status."""

    project_id: str
    path: str
    cache_hit: bool
    cache_key: str
    file_count: int
    symbol_count: int
    files: list[FileMapEntryOut]
    modules: dict[str, list[SymbolIndexEntryOut]]
    symbols: list[SymbolIndexEntryOut]


def _actor(request: Request) -> str | None:
    return getattr(request.state, "user_id", None)


def _atlas_cache_key(project_id: str, rel_path: str, task_id: str | None) -> str:
    scope_name = task_id or "main"
    return f"{ATLAS_CACHE_PREFIX}{project_id}:{scope_name}:{rel_path}"


def _read_atlas_cache(key: str) -> dict[str, Any] | None:
    try:
        raw = default_store().client.get(key)
    except (redis.RedisError, OSError):
        logger.debug("atlas map cache read skipped; Valkey unreachable", exc_info=True)
        return None
    if not raw:
        return None
    try:
        decoded = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        data = json.loads(decoded)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _write_atlas_cache(key: str, payload: dict[str, Any]) -> None:
    try:
        default_store().client.setex(key, ATLAS_CACHE_TTL_SECONDS, json.dumps(payload))
    except (redis.RedisError, OSError):
        logger.debug("atlas map cache write skipped; Valkey unreachable", exc_info=True)


def _invalidate_atlas_cache(project_id: str) -> None:
    pattern = f"{ATLAS_CACHE_PREFIX}{project_id}:*"
    try:
        client = default_store().client
        keys = list(client.scan_iter(match=pattern, count=200))
        if keys:
            client.delete(*keys)
    except (redis.RedisError, OSError):
        logger.debug("atlas map cache invalidation skipped; Valkey unreachable", exc_info=True)


def _extract_ts_symbols(source: str, rel_path: str) -> list[dict[str, Any]]:
    module_name = rel_path.rsplit(".", 1)[0].replace("/", ".")
    items: list[dict[str, Any]] = []
    for lineno, line in enumerate(source.splitlines(), start=1):
        for kind, pattern in _TS_SYMBOL_PATTERNS:
            match = pattern.match(line)
            if match:
                name = match.group(1)
                items.append({
                    "symbol": f"{module_name}.{name}" if module_name else name,
                    "name": name,
                    "kind": kind,
                    "file_path": rel_path,
                    "lineno": lineno,
                })
                break
    return items


def _extract_file_symbols(path: Path, rel_path: str, project_id: str) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix != ".py" and suffix not in TS_EXTS:
        return []
    text = worktree_files._read_text(path)
    if text is None:
        return []
    if suffix == ".py":
        parsed = ast_indexer.extract_python_ast(text, file_path=rel_path, project_id=project_id)
        return [
            {
                "symbol": node["symbol"],
                "name": node["name"],
                "kind": node["kind"],
                "file_path": node["file_path"],
                "lineno": int(node.get("lineno") or 0),
            }
            for node in parsed.get("nodes", [])
        ]
    return _extract_ts_symbols(text, rel_path)


def _build_repo_map(
    base: Path,
    target: Path,
    rel_dir: str,
    project_id: str,
    cache_key: str,
    max_files: int,
) -> dict[str, Any]:
    scanned = worktree_files._walk(target, base)[:max_files]
    files: list[dict[str, Any]] = []
    modules: dict[str, list[dict[str, Any]]] = {}
    symbols: list[dict[str, Any]] = []
    for file_path in scanned:
        rel_path = file_path.relative_to(base).as_posix()
        files.append({
            "path": rel_path,
            "name": file_path.name,
            "ext": file_path.suffix.lower(),
            "size": file_path.stat().st_size,
        })
        file_symbols = _extract_file_symbols(file_path, rel_path, project_id)
        if file_symbols:
            modules[rel_path] = file_symbols
            symbols.extend(file_symbols)
    return {
        "project_id": project_id,
        "path": rel_dir,
        "cache_hit": False,
        "cache_key": cache_key,
        "file_count": len(files),
        "symbol_count": len(symbols),
        "files": files,
        "modules": modules,
        "symbols": symbols,
    }


def _notify_file_written(db: Session, project_id: str, rel_path: str, task_id: str | None) -> None:
    _invalidate_atlas_cache(project_id)
    try:
        from services import proof_ledger
    except ImportError:
        proof_ledger = None  # type: ignore[assignment]
    if proof_ledger is not None:
        proof_ledger.mark_stale_for_paths(db, project_id, [rel_path])
    try:
        from services import wiki_cache
    except ImportError:
        wiki_cache = None  # type: ignore[assignment]
    if wiki_cache is not None:
        wiki_cache.invalidate_project_cache(project_id)
    events.emit(
        db,
        "file_changed",
        {"project_id": project_id, "path": rel_path, "task_id": task_id, "action": "write"},
        event_type="file.write",
        project_id=project_id,
    )
    db.commit()


@router.get("", response_model=FileListOut, summary="List files and directories in a project worktree")
def list_files(
    project_id: str, path: str = ".", task_id: str | None = None, db: Session = Depends(get_db)
) -> dict[str, Any]:
    base = worktree_files.resolve_root(db, project_id, task_id)
    rel, target = worktree_files.resolve_target(base, path.strip() or ".")
    if not target.is_dir():
        raise NotFoundError(f"directory {rel} not found")
    entries = []
    for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if child.name == ".git":
            continue
        child_rel = child.relative_to(base).as_posix()
        entries.append(
            {
                "name": child.name,
                "path": child_rel,
                "is_dir": child.is_dir(),
                "size": child.stat().st_size if child.is_file() else None,
            }
        )
    return {"project_id": project_id, "path": rel.as_posix(), "entries": entries}


@router.get(
    "/map",
    response_model=FileMapOut,
    summary="Return fast indexed project file tree and Python/TS symbol RepoMap with Valkey cache status",
)
def file_map(
    project_id: str,
    path: str = ".",
    task_id: str | None = None,
    refresh: bool = False,
    max_files: int = Query(default=1000, ge=1, le=5000),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Index files and Python/TS symbols in a project worktree, served via Valkey hot cache."""
    base = worktree_files.resolve_root(db, project_id, task_id)
    rel, target = worktree_files.resolve_target(base, path.strip() or ".")
    if not target.is_dir():
        raise NotFoundError(f"directory {rel} not found")
    rel_dir = rel.as_posix()
    cache_key = _atlas_cache_key(project_id, rel_dir, task_id)
    if not refresh:
        cached = _read_atlas_cache(cache_key)
        if cached is not None:
            return {**cached, "cache_hit": True, "cache_key": cache_key}
    payload = _build_repo_map(base, target, rel_dir, project_id, cache_key, max_files)
    _write_atlas_cache(cache_key, payload)
    return payload


@router.get(
    "/search",
    response_model=FileSearchOut,
    summary="Search text in a project worktree, read-only and audited",
)
def search_files(
    project_id: str,
    request: Request,
    q: str,
    path: str = ".",
    task_id: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    result = worktree_files.search(db, project_id, q, path, task_id)
    audit.record(
        "file.search",
        actor_user_id=_actor(request),
        project_id=project_id,
        target=f"{result['path']}:{result['query'][:80]}",
    )
    return result


@router.get("/content", response_model=FileContentOut, summary="Read a file from a project worktree")
def read_file(
    project_id: str, path: str, task_id: str | None = None, db: Session = Depends(get_db)
) -> dict[str, Any]:
    base = worktree_files.resolve_root(db, project_id, task_id)
    rel, target = worktree_files.resolve_target(base, path)
    if not target.is_file():
        raise NotFoundError(f"file {rel} not found")
    raw = target.read_bytes()
    if len(raw) > MAX_READ_BYTES:
        raise ValidationFailed("file exceeds maximum readable size", field="path")
    return {
        "project_id": project_id,
        "path": rel.as_posix(),
        "size": len(raw),
        "content": raw.decode("utf-8", errors="replace"),
    }


@router.put("/content", response_model=FileWriteOut, summary="Write a file in a project worktree")
def write_file(
    project_id: str, body: WriteFileIn, request: Request, db: Session = Depends(get_db)
) -> dict[str, Any]:
    base = worktree_files.resolve_root(db, project_id, body.task_id)
    rel, target = worktree_files.resolve_target(base, body.path)
    rel_posix = rel.as_posix()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body.content, encoding="utf-8")
    audit.record(
        "file.write",
        actor_user_id=_actor(request),
        project_id=project_id,
        target=rel_posix,
    )
    _notify_file_written(db, project_id, rel_posix, body.task_id)
    return {"project_id": project_id, "path": rel_posix, "size": target.stat().st_size}

"""Karpathy 3-Layer Wiki (raw sources, compiled pages, schema index) with Valkey hot cache."""
from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any

import redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import settings
from lib.exceptions import NotFoundError, ValidationFailed
from lib.timeutil import iso, utcnow
from models.knowledge import KnowledgeRecord
from models.project import Project

logger = logging.getLogger(__name__)

CACHE_PREFIX = "aide:wiki:"
CACHE_TTL_SECONDS = 300
CONNECT_TIMEOUT_SECONDS = 1.5
MAX_SCAN_FILES = 300
MAX_FILE_BYTES = 262_144
SKIP_DIRS = frozenset({
    ".git", "node_modules", "__pycache__", ".venv", "venv", "dist",
    ".pytest_cache", ".hypothesis", ".mypy_cache", "backups",
})
WIKI_ROOTS = ("docs", ".agents", "wiki", ".kiro/specs")
MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#\s]+)(?:#[^)]*)?\)")
WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]")
HEADING_RE = re.compile(r"^#{1,3}\s+(.+)$", re.MULTILINE)
WORD_RE = re.compile(r"[a-z0-9_]+")
STALE_MARKER_RE = re.compile(r"\b(DEPRECATED|SUPERSEDED|TODO:\s*update|FIXME)\b")
NEGATION_RE = re.compile(r"\b(must not|never|forbidden|disabled|retired|prohibited)\b", re.IGNORECASE)
AFFIRM_RE = re.compile(r"\b(must|required|enabled|active|mandatory|always)\b", re.IGNORECASE)
MODALITY_WORDS = frozenset({
    "must", "not", "never", "forbidden", "disabled", "retired", "prohibited",
    "required", "enabled", "active", "mandatory", "always",
})
STOP_WORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "have",
    "not", "but", "into", "will", "can", "all", "has", "use", "using", "about",
}) | MODALITY_WORDS


def _get_redis() -> redis.Redis:
    return redis.Redis.from_url(
        settings.valkey_url,
        socket_connect_timeout=CONNECT_TIMEOUT_SECONDS,
        socket_timeout=CONNECT_TIMEOUT_SECONDS,
        decode_responses=True,
    )


def cache_prefix_for(project_id: str) -> str:
    """Return the Valkey key prefix for one project's wiki cache."""
    return f"{CACHE_PREFIX}{project_id}:"


def _query_cache_key(project_id: str, question: str) -> str:
    normalized = " ".join(question.strip().lower().split())
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
    return f"{cache_prefix_for(project_id)}q:{digest}"


def _cache_get(key: str) -> dict[str, Any] | None:
    try:
        raw = _get_redis().get(key)
    except (redis.RedisError, OSError):
        logger.debug("wiki cache get skipped; Valkey unreachable", exc_info=True)
        return None
    if not raw:
        return None
    try:
        parsed = json.loads(raw if isinstance(raw, str) else raw.decode("utf-8"))
    except (ValueError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _cache_set(key: str, value: dict[str, Any], ttl: int = CACHE_TTL_SECONDS) -> None:
    try:
        _get_redis().setex(key, ttl, json.dumps(value))
    except (redis.RedisError, OSError):
        logger.debug("wiki cache set skipped; Valkey unreachable", exc_info=True)


def invalidate_project_cache(project_id: str) -> None:
    """Delete all cached wiki entries for a project, safely ignoring Valkey outages."""
    prefix = cache_prefix_for(project_id)
    try:
        client = _get_redis()
        keys = [f"{prefix}overview", f"{prefix}audit"]
        for key in client.scan_iter(match=f"{prefix}*", count=200):
            keys.append(key.decode("utf-8") if isinstance(key, bytes) else str(key))
        client.delete(*dict.fromkeys(keys))
    except (redis.RedisError, OSError):
        logger.debug("wiki cache invalidate skipped; Valkey unreachable", exc_info=True)


def _require_project(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"project {project_id} not found")
    return project


def _safe_read_markdown(file_path: Path) -> str | None:
    try:
        if file_path.stat().st_size > MAX_FILE_BYTES:
            return None
        raw = file_path.read_bytes()
    except OSError:
        return None
    return None if b"\x00" in raw else raw.decode("utf-8", errors="replace")


def _walk_md_target(target: Path, root: Path, found: list[Path], seen: set[Path]) -> None:
    if target.is_symlink():
        return
    if target.is_file() and target.suffix.lower() == ".md":
        resolved = target.resolve()
        if resolved not in seen and root in resolved.parents:
            seen.add(resolved)
            found.append(resolved)
        return
    if not target.is_dir():
        return
    stack = [target]
    while stack and len(found) < MAX_SCAN_FILES:
        for child in sorted(stack.pop().iterdir(), key=lambda p: p.name, reverse=True):
            if child.is_symlink() or child.name in SKIP_DIRS:
                continue
            if child.is_dir():
                stack.append(child)
            elif child.is_file() and child.suffix.lower() == ".md":
                resolved = child.resolve()
                if resolved not in seen and root in resolved.parents:
                    seen.add(resolved)
                    found.append(resolved)


def _collect_md_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    found: list[Path] = []
    seen: set[Path] = set()
    candidates = [root / n for n in ("README.md", "AGENTS.md", "CHANGELOG.md")]
    candidates.extend(root / rel for rel in WIKI_ROOTS if (root / rel).is_dir())
    for item in candidates:
        if len(found) >= MAX_SCAN_FILES:
            break
        _walk_md_target(item, root, found, seen)
    return sorted(found, key=lambda p: p.as_posix())


def _scan_workspace_pages(project: Project) -> list[dict[str, Any]]:
    raw_root = (project.root_path or "").strip()
    if not raw_root:
        return []
    root = Path(raw_root).resolve()
    pages: list[dict[str, Any]] = []
    for file_path in _collect_md_files(root):
        text = _safe_read_markdown(file_path)
        if text is None:
            continue
        rel = file_path.relative_to(root).as_posix()
        headings = [h.strip()[:120] for h in HEADING_RE.findall(text)[:8]]
        stat = file_path.stat()
        pages.append({
            "path": rel,
            "title": headings[0] if headings else file_path.stem,
            "headings": headings,
            "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "size_bytes": stat.st_size,
            "mtime": stat.st_mtime,
            "layer": "raw_sources" if "/raw/" in rel else "compiled_wiki",
            "text": text,
        })
    return pages


def _db_records(db: Session, project_id: str) -> list[KnowledgeRecord]:
    stmt = (
        select(KnowledgeRecord)
        .where(KnowledgeRecord.project_id == project_id)
        .order_by(KnowledgeRecord.updated_at.desc())
    )
    return list(db.scalars(stmt))


def _page_summary(page: dict[str, Any]) -> dict[str, Any]:
    return {k: page[k] for k in ("path", "title", "headings", "content_hash", "size_bytes", "layer")}


def _record_summary(rec: KnowledgeRecord) -> dict[str, Any]:
    return {
        "id": rec.id, "kind": rec.kind, "title": rec.title, "source_path": rec.source_path,
        "source_task_id": rec.source_task_id, "content_hash": rec.content_hash,
        "updated_at": iso(rec.updated_at),
    }


def get_wiki_overview(db: Session, project_id: str) -> dict[str, Any]:
    """Return the Karpathy 3-layer wiki overview for a project, served from Valkey when cached."""
    key = f"{cache_prefix_for(project_id)}overview"
    cached = _cache_get(key)
    if cached is not None:
        return {**cached, "cache_hit": True, "cache_key": key}
    project = _require_project(db, project_id)
    ws_pages = _scan_workspace_pages(project)
    records = _db_records(db, project_id)
    raw_ws = [_page_summary(p) for p in ws_pages if p["layer"] == "raw_sources"]
    compiled_ws = [_page_summary(p) for p in ws_pages if p["layer"] == "compiled_wiki"]
    db_raw = [_record_summary(r) for r in records if r.kind != "decision"]
    db_compiled = [_record_summary(r) for r in records if r.kind == "decision"]
    index = (
        [{"title": p["title"], "ref": p["path"], "source": "workspace"} for p in compiled_ws[:40]]
        + [{"title": r["title"], "ref": r["id"], "source": "db"} for r in db_compiled[:20]]
    )
    result: dict[str, Any] = {
        "project_id": project_id, "project_name": project.name, "cache_key": key, "cache_hit": False,
        "layers": {
            "raw_sources": {"workspace_count": len(raw_ws), "db_count": len(db_raw),
                            "items": [*raw_ws[:30], *db_raw[:30]]},
            "compiled_wiki": {"workspace_count": len(compiled_ws), "db_count": len(db_compiled),
                              "page_count": len(compiled_ws) + len(db_compiled),
                              "pages": [*compiled_ws[:40], *db_compiled[:20]]},
            "schema": {"version": "1.0", "layers": ["raw_sources", "compiled_wiki", "schema"],
                       "cache_prefix": cache_prefix_for(project_id), "ttl_seconds": CACHE_TTL_SECONDS,
                       "index": index},
        },
        "total_pages": len(ws_pages), "total_records": len(records), "generated_at": utcnow().isoformat(),
    }
    _cache_set(key, result)
    return result


def _tokenize(text: str) -> list[str]:
    return list(dict.fromkeys(t for t in WORD_RE.findall(text.lower()) if len(t) > 1 and t not in STOP_WORDS))


def _snippet(text: str, terms: list[str], limit: int = 240) -> str:
    cleaned = " ".join(text.split())
    lower = cleaned.lower()
    pos = min((lower.find(term) for term in terms if term in lower), default=0)
    start = max(0, pos - 60)
    return cleaned[start : start + limit]


def _score_match(title: str, body: str, ref: str, terms: list[str]) -> float:
    if not terms:
        return 0.0
    title_l, ref_l, body_l = title.lower(), ref.lower(), body.lower()
    score = sum(
        2.0 if t in title_l else (1.5 if t in ref_l else (1.0 if t in body_l else 0.0))
        for t in terms
    )
    return round(score / len(terms), 4)


def _rank_sources(
    ws_pages: list[dict[str, Any]],
    records: list[KnowledgeRecord],
    terms: list[str],
) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for rec in records:
        score = _score_match(rec.title, rec.content, rec.source_path or rec.id, terms)
        if score > 0:
            hits.append({
                "source_type": "db", "layer": "compiled_wiki" if rec.kind == "decision" else "raw_sources",
                "id": rec.id, "path": rec.source_path or rec.id, "title": rec.title,
                "kind": rec.kind, "score": score, "snippet": _snippet(rec.content, terms),
            })
    for page in ws_pages:
        score = _score_match(page["title"], page["text"], page["path"], terms)
        if score > 0:
            hits.append({
                "source_type": "workspace", "layer": page["layer"], "id": page["path"],
                "path": page["path"], "title": page["title"], "kind": "markdown",
                "score": score, "snippet": _snippet(page["text"], terms),
            })
    hits.sort(key=lambda item: (item["score"], item["title"]), reverse=True)
    return hits[:12]


def query_wiki(db: Session, project_id: str, question: str) -> dict[str, Any]:
    """Query DB knowledge and workspace Markdown via Valkey hot cache (fallback-safe)."""
    cleaned = (question or "").strip()
    if not cleaned:
        raise ValidationFailed("question must be non-empty", field="question")
    key = _query_cache_key(project_id, cleaned)
    cached = _cache_get(key)
    if cached is not None:
        return {**cached, "cache_hit": True, "cache_key": key}
    project = _require_project(db, project_id)
    terms = _tokenize(cleaned)
    sources = _rank_sources(_scan_workspace_pages(project), _db_records(db, project_id), terms)
    if sources:
        lines = [f"- {s['title']} ({s['path']}): {s['snippet']}" for s in sources[:4]]
        answer = f"Found {len(sources)} matching wiki sources:\n" + "\n".join(lines)
    else:
        answer = f"No matching wiki sources found for project {project_id}."
    result: dict[str, Any] = {
        "project_id": project_id, "question": cleaned, "answer": answer, "sources": sources,
        "cache_key": key, "cache_hit": False, "cached_ttl_seconds": CACHE_TTL_SECONDS,
        "generated_at": utcnow().isoformat(),
    }
    _cache_set(key, result)
    return result


def _check_broken_refs(root: Path | None, ws_pages: list[dict[str, Any]]) -> list[dict[str, str]]:
    broken: list[dict[str, str]] = []
    known_paths = {p["path"].lower() for p in ws_pages}
    known_stems = {Path(p["path"]).stem.lower() for p in ws_pages}
    external = ("http://", "https://", "mailto:", "sidecar://", "data:", "tel:")
    for page in ws_pages:
        page_dir = (root / page["path"]).parent if root is not None else None
        for link in MD_LINK_RE.findall(page["text"]):
            target = link.strip()
            if not target or target.lower().startswith(external):
                continue
            if page_dir is not None and not (page_dir / target).resolve().exists():
                broken.append({"source": page["path"], "kind": "markdown_link", "target": target})
        for wiki_target in WIKILINK_RE.findall(page["text"]):
            norm = wiki_target.strip().lower()
            if norm and norm not in known_stems and f"{norm}.md" not in known_paths:
                broken.append({"source": page["path"], "kind": "wikilink", "target": wiki_target.strip()})
    return broken


def _check_stale_claims(
    ws_pages: list[dict[str, Any]], records: list[KnowledgeRecord]
) -> list[dict[str, str]]:
    stale: list[dict[str, str]] = []
    by_path = {p["path"]: p for p in ws_pages}
    for page in ws_pages:
        match = STALE_MARKER_RE.search(page["text"])
        if match:
            stale.append({"source": page["path"], "reason": f"contains marker '{match.group(1)}'"})
    for rec in records:
        if rec.source_path not in by_path:
            continue
        page = by_path[rec.source_path]
        disk_hash = hashlib.sha256(
            f"{rec.kind.strip().lower()}\n{rec.title.strip()}\n{page['text'].strip()}".encode("utf-8")
        ).hexdigest()
        if rec.updated_at and rec.updated_at.timestamp() < page["mtime"]:
            stale.append({"source": rec.id, "reason": f"older than workspace file {rec.source_path}"})
        elif rec.content_hash != disk_hash and rec.content.strip() != page["text"].strip():
            stale.append({"source": rec.id, "reason": f"content differs from {rec.source_path}"})
    return stale


def _polarity_for(text: str) -> str | None:
    has_neg = bool(NEGATION_RE.search(text))
    stripped = NEGATION_RE.sub(" ", text)
    has_aff = bool(AFFIRM_RE.search(stripped))
    if has_neg and not has_aff:
        return "negative"
    if has_aff and not has_neg:
        return "affirmative"
    return None


def _check_contradictions(
    ws_pages: list[dict[str, Any]], records: list[KnowledgeRecord]
) -> list[dict[str, str]]:
    contradictions: list[dict[str, str]] = []
    by_topic: dict[str, list[tuple[str, str]]] = {}
    for rec in records:
        if rec.source_path:
            by_topic.setdefault(f"path:{rec.source_path}", []).append((rec.id, rec.content_hash))
    for key, entries in by_topic.items():
        if len({h for _, h in entries}) > 1:
            contradictions.append({"topic": key, "reason": f"conflicting DB hashes across {len(entries)} records"})
    seen_pairs: dict[str, tuple[str, str]] = {}
    for page in ws_pages:
        for raw_line in page["text"].splitlines():
            clean = raw_line.strip()
            pol = _polarity_for(clean)
            if not pol or len(clean) < 16:
                continue
            terms = sorted(_tokenize(clean))
            if len(terms) < 3:
                continue
            sig = " ".join(terms[:4])
            prev = seen_pairs.get(sig)
            if prev is None:
                seen_pairs[sig] = (page["path"], pol)
            elif prev[0] != page["path"] and prev[1] != pol:
                contradictions.append({
                    "topic": sig,
                    "reason": f"{prev[0]} ({prev[1]}) conflicts with {page['path']} ({pol})",
                })
    return contradictions[:50]


def audit_wiki(db: Session, project_id: str) -> dict[str, Any]:
    """Audit wiki pages and DB records for broken refs, stale claims, and contradictions."""
    project = _require_project(db, project_id)
    root = Path(project.root_path).resolve() if (project.root_path or "").strip() else None
    ws_pages = _scan_workspace_pages(project)
    records = _db_records(db, project_id)
    broken_refs = _check_broken_refs(root, ws_pages)
    stale_claims = _check_stale_claims(ws_pages, records)
    contradictions = _check_contradictions(ws_pages, records)
    result: dict[str, Any] = {
        "project_id": project_id,
        "healthy": not broken_refs and not stale_claims and not contradictions,
        "page_count": len(ws_pages), "db_record_count": len(records),
        "broken_refs": broken_refs, "stale_claims": stale_claims, "contradictions": contradictions,
        "summary": {
            "broken_refs": len(broken_refs),
            "stale_claims": len(stale_claims),
            "contradictions": len(contradictions),
        },
        "audited_at": utcnow().isoformat(),
    }
    _cache_set(f"{cache_prefix_for(project_id)}audit", result)
    return result

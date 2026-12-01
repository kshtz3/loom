"""Project-scoped Knowledge_Store with gateway embeddings, token-budgeted search, and consolidation."""
import hashlib
import logging
import math
import re
from typing import Any
from uuid import uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import settings
from lib.exceptions import NotFoundError, ValidationFailed
from lib.timeutil import utcnow
from models.knowledge import KNOWLEDGE_KINDS, KnowledgeRecord

logger = logging.getLogger(__name__)
EMBEDDING_TIMEOUT_SECONDS = 2.0
CHARS_PER_TOKEN = 4


def estimate_tokens(text: str) -> int:
    """Estimate token count using ~4 characters per token."""
    if not text:
        return 0
    return max(1, (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN)


def _validate_non_empty(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationFailed(f"{field} must be a non-empty string", field=field)
    return value.strip()


def _content_hash(kind: str, title: str, content: str) -> str:
    payload = f"{kind.strip().lower()}\n{title.strip()}\n{content.strip()}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _source_entry(task_id: str | None, path: str | None) -> dict[str, Any] | None:
    if not task_id and not path:
        return None
    return {
        "task_id": task_id,
        "path": path,
        "recorded_at": utcnow().isoformat(),
    }


def _merge_links(existing: list[dict[str, Any]] | None, incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen: set[tuple[str | None, str | None]] = set()
    for item in [*(existing or []), *incoming]:
        if not isinstance(item, dict):
            continue
        key = (item.get("task_id"), item.get("path"))
        if key in seen:
            continue
        seen.add(key)
        merged.append(dict(item))
    return merged


def request_embedding(text: str) -> list[float] | None:
    """Request an embedding vector through loom-gateway; returns None if unavailable."""
    cleaned = text.strip()
    if not cleaned:
        return None
    url = settings.gateway_url.rstrip("/") + "/v1/embeddings"
    try:
        resp = httpx.post(url, json={"input": cleaned[:8000]}, timeout=EMBEDDING_TIMEOUT_SECONDS,
                          headers={"Authorization": f"Bearer {settings.gateway_token}"})
        if resp.status_code != 200:
            return None
        data = resp.json()
        vec = data.get("embedding")
        if not vec and isinstance(data.get("data"), list) and data["data"]:
            vec = data["data"][0].get("embedding")
        if isinstance(vec, list) and all(isinstance(x, (int, float)) for x in vec):
            return [float(x) for x in vec]
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        logger.debug("gateway embedding unavailable: %s", exc.__class__.__name__)
    return None


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_]+", text.lower())


def _score_record(record: KnowledgeRecord, query_terms: list[str], query_vec: list[float] | None) -> float:
    score = 0.0
    if query_terms:
        haystack = f"{record.title} {record.content} {record.source_path or ''}".lower()
        hits = sum(1 for term in query_terms if term in haystack)
        score += hits / len(query_terms)
    if query_vec and isinstance(record.embedding, list) and record.embedding:
        score += max(0.0, _cosine_similarity(query_vec, record.embedding))
    return score


def serialize_record(record: KnowledgeRecord) -> dict[str, Any]:
    """Serialize a KnowledgeRecord for API and MCP responses."""
    return {
        "id": record.id,
        "project_id": record.project_id,
        "kind": record.kind,
        "title": record.title,
        "content": record.content,
        "source_task_id": record.source_task_id,
        "source_path": record.source_path,
        "source_links": list(record.source_links or []),
        "content_hash": record.content_hash,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }


def index_record(
    db: Session,
    *,
    project_id: str,
    kind: str,
    title: str,
    content: str,
    source_task_id: str | None = None,
    source_path: str | None = None,
    embedding: list[float] | None = None,
) -> KnowledgeRecord:
    """Create or update a project-scoped knowledge record."""
    pid = _validate_non_empty(project_id, "project_id")
    k = _validate_non_empty(kind, "kind")
    if k not in KNOWLEDGE_KINDS:
        raise ValidationFailed(f"kind must be one of {', '.join(KNOWLEDGE_KINDS)}", field="kind")
    clean_title = _validate_non_empty(title, "title")[:240]
    clean_content = _validate_non_empty(content, "content")
    digest = _content_hash(k, clean_title, clean_content)
    link = _source_entry(source_task_id, source_path)
    incoming_links = [link] if link else []

    existing = None
    if source_path:
        existing = db.scalar(
            select(KnowledgeRecord).where(
                KnowledgeRecord.project_id == pid,
                KnowledgeRecord.kind == k,
                KnowledgeRecord.source_path == source_path,
            )
        )

    vec = embedding if embedding is not None else request_embedding(f"{clean_title}\n{clean_content}")
    now = utcnow()
    if existing is not None:
        existing.title = clean_title
        existing.content = clean_content
        existing.content_hash = digest
        if source_task_id:
            existing.source_task_id = source_task_id
        if vec is not None:
            existing.embedding = vec
        existing.source_links = _merge_links(existing.source_links, incoming_links)
        existing.updated_at = now
        db.commit()
        db.refresh(existing)
        return existing

    record = KnowledgeRecord(
        id=f"kn_{uuid4().hex[:16]}",
        project_id=pid,
        kind=k,
        title=clean_title,
        content=clean_content,
        source_task_id=source_task_id,
        source_path=source_path,
        source_links=incoming_links,
        content_hash=digest,
        embedding=vec,
        created_at=now,
        updated_at=now,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def _truncate_content(title: str, content: str, remaining_tokens: int) -> str | None:
    title_tokens = estimate_tokens(title)
    content_budget = remaining_tokens - title_tokens
    if content_budget <= 0:
        return None
    max_chars = content_budget * CHARS_PER_TOKEN
    if len(content) <= max_chars:
        return content
    if max_chars <= 3:
        return content[:max_chars]
    return content[: max_chars - 3] + "..."


def search_knowledge(
    db: Session,
    *,
    project_id: str,
    query: str,
    token_budget: int = 2000,
    limit: int = 10,
    kind: str | None = None,
) -> list[dict[str, Any]]:
    """Search knowledge records strictly filtered to project_id and truncated to token_budget."""
    pid = _validate_non_empty(project_id, "project_id")
    if token_budget <= 0 or limit <= 0:
        return []

    stmt = select(KnowledgeRecord).where(KnowledgeRecord.project_id == pid)
    if kind:
        stmt = stmt.where(KnowledgeRecord.kind == kind)
    rows = list(db.scalars(stmt))

    query_terms = _tokenize(query or "")
    query_vec = request_embedding(query) if query and query.strip() else None
    scored = [(_score_record(row, query_terms, query_vec), row) for row in rows]
    scored.sort(key=lambda item: (item[0], item[1].updated_at.timestamp() if item[1].updated_at else 0.0), reverse=True)

    results: list[dict[str, Any]] = []
    remaining = token_budget
    for score, row in scored[:limit]:
        if remaining <= 0:
            break
        item = serialize_record(row)
        item["score"] = round(score, 4)
        needed = estimate_tokens(row.title) + estimate_tokens(row.content)
        if needed <= remaining:
            results.append(item)
            remaining -= needed
            continue
        clipped = _truncate_content(row.title, row.content, remaining)
        if clipped is None:
            break
        item["content"] = clipped
        item["truncated"] = True
        results.append(item)
        break
    return results


def write_task_finding(
    db: Session,
    *,
    project_id: str,
    task_id: str,
    title: str,
    content: str,
    source_path: str | None = None,
    kind: str = "finding",
) -> KnowledgeRecord:
    """Persist a task finding linked to its source task and timestamp."""
    clean_task_id = _validate_non_empty(task_id, "task_id")
    return index_record(
        db,
        project_id=project_id,
        kind=kind,
        title=title,
        content=content,
        source_task_id=clean_task_id,
        source_path=source_path,
    )


def consolidate_duplicates(db: Session, *, project_id: str) -> dict[str, Any]:
    """Merge duplicate records within a project while preserving all unique source links."""
    pid = _validate_non_empty(project_id, "project_id")
    rows = list(
        db.scalars(
            select(KnowledgeRecord)
            .where(KnowledgeRecord.project_id == pid)
            .order_by(KnowledgeRecord.created_at.asc())
        )
    )
    groups: dict[str, list[KnowledgeRecord]] = {}
    for row in rows:
        groups.setdefault(row.content_hash, []).append(row)

    merged_groups = 0
    removed_count = 0
    for group in groups.values():
        if len(group) < 2:
            continue
        merged_groups += 1
        keeper = group[0]
        all_links = list(keeper.source_links or [])
        for dup in group[1:]:
            extra = list(dup.source_links or [])
            fallback = _source_entry(dup.source_task_id, dup.source_path)
            if fallback:
                extra.append(fallback)
            all_links = _merge_links(all_links, extra)
            if not keeper.source_task_id and dup.source_task_id:
                keeper.source_task_id = dup.source_task_id
            if not keeper.source_path and dup.source_path:
                keeper.source_path = dup.source_path
            db.delete(dup)
            removed_count += 1
        keeper.source_links = all_links
        keeper.updated_at = utcnow()
    if removed_count:
        db.commit()
    return {"project_id": pid, "merged_groups": merged_groups, "removed_count": removed_count}


def get_record(db: Session, *, project_id: str, record_id: str) -> KnowledgeRecord:
    """Fetch a single knowledge record strictly within project_id."""
    pid = _validate_non_empty(project_id, "project_id")
    rid = _validate_non_empty(record_id, "record_id")
    row = db.scalar(
        select(KnowledgeRecord).where(KnowledgeRecord.id == rid, KnowledgeRecord.project_id == pid)
    )
    if row is None:
        raise NotFoundError(f"knowledge record {rid} not found in project {pid}")
    return row

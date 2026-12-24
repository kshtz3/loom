"""Persisted AST code graph store with incremental SHA-256 re-indexing and lexical search (14.1b)."""
from __future__ import annotations

import ast
import hashlib
import math
import re
from collections import Counter, deque
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from knowledge.ast_indexer import _AstGraphVisitor
from lib.timeutil import utcnow
from models.code_graph import CodeGraphEdge, CodeGraphNode

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")


def _module_name(file_path: str) -> str:
    clean = file_path.replace("\\", "/").strip("/")
    if clean.endswith(".py"):
        clean = clean[:-3]
    return clean.replace("/", ".")


def _tokenize(text: str) -> list[str]:
    return [tok.lower() for tok in _TOKEN_RE.findall(text)]


def upsert_file_graph(
    db: Session,
    *,
    project_id: str,
    file_path: str,
    source_text: str,
) -> dict[str, Any]:
    """Incrementally index a Python file into code_graph_nodes and code_graph_edges.

    Skips DB writes when the stored file_sha256 already matches source_text.
    """
    digest = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
    existing_hash = db.scalar(
        select(CodeGraphNode.file_sha256)
        .where(CodeGraphNode.project_id == project_id, CodeGraphNode.file_path == file_path)
        .limit(1)
    )
    if existing_hash == digest:
        return {"skipped": True, "file_sha256": digest, "nodes": 0, "edges": 0}

    try:
        tree = ast.parse(source_text, filename=file_path)
    except SyntaxError:
        return {"skipped": True, "error": "syntax_error", "file_sha256": digest, "nodes": 0, "edges": 0}

    visitor = _AstGraphVisitor(project_id, file_path, _module_name(file_path))
    visitor.visit(tree)

    db.execute(delete(CodeGraphNode).where(CodeGraphNode.project_id == project_id, CodeGraphNode.file_path == file_path))
    db.execute(delete(CodeGraphEdge).where(CodeGraphEdge.project_id == project_id, CodeGraphEdge.file_path == file_path))

    now = utcnow()
    for node in visitor.nodes:
        db.add(CodeGraphNode(
            project_id=project_id,
            symbol=str(node["symbol"])[:300],
            kind=str(node.get("kind", "function"))[:32],
            file_path=file_path,
            line=int(node.get("line", 1)),
            docstring=str(node.get("docstring") or ""),
            file_sha256=digest,
            updated_at=now,
        ))
    for edge in visitor.edges:
        db.add(CodeGraphEdge(
            project_id=project_id,
            source_symbol=str(edge.get("source", ""))[:300],
            target_symbol=str(edge.get("target", ""))[:300],
            kind=str(edge.get("kind", "calls"))[:32],
            file_path=file_path,
        ))
    db.commit()
    return {"skipped": False, "file_sha256": digest, "nodes": len(visitor.nodes), "edges": len(visitor.edges)}


def search_symbols_bm25(
    db: Session,
    *,
    project_id: str,
    query: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Rank project-scoped symbols against query using deterministic BM25 scoring."""
    q_tokens = _tokenize(query)
    if not q_tokens:
        return []
    rows = db.scalars(select(CodeGraphNode).where(CodeGraphNode.project_id == project_id)).all()
    if not rows:
        return []

    docs = [_tokenize(f"{r.symbol} {r.file_path} {r.docstring}") for r in rows]
    avgdl = sum(len(d) for d in docs) / max(1, len(docs))
    df: Counter[str] = Counter()
    for d in docs:
        for tok in set(d):
            df[tok] += 1

    scored: list[tuple[float, CodeGraphNode]] = []
    k1, b = 1.5, 0.75
    n_docs = len(docs)
    for row, d in zip(rows, docs):
        tf = Counter(d)
        score = 0.0
        dl = len(d)
        for tok in q_tokens:
            freq = tf.get(tok, 0)
            if not freq:
                continue
            idf = math.log(1.0 + (n_docs - df[tok] + 0.5) / (df[tok] + 0.5))
            denom = freq + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
            score += idf * (freq * (k1 + 1.0)) / max(1e-9, denom)
        if score > 0.0:
            scored.append((score, row))

    scored.sort(key=lambda item: (-item[0], item[1].symbol))
    return [
        {
            "symbol": row.symbol,
            "kind": row.kind,
            "file_path": row.file_path,
            "line": row.line,
            "score": round(score, 4),
        }
        for score, row in scored[: max(1, limit)]
    ]


def neighbors_from_db(
    db: Session,
    *,
    project_id: str,
    symbol: str,
    depth: int = 1,
) -> list[dict[str, str]]:
    """Traverse persisted outgoing edges up to `depth` hops within a single project_id."""
    max_depth = max(1, min(4, depth))
    visited: set[str] = {symbol}
    queue: deque[tuple[str, int]] = deque([(symbol, 0)])
    result: list[dict[str, str]] = []
    while queue:
        current, hop = queue.popleft()
        if hop >= max_depth:
            continue
        edges = db.scalars(
            select(CodeGraphEdge).where(
                CodeGraphEdge.project_id == project_id,
                CodeGraphEdge.source_symbol == current,
            )
        ).all()
        for edge in edges:
            result.append({"source": edge.source_symbol, "target": edge.target_symbol, "kind": edge.kind})
            if edge.target_symbol not in visited:
                visited.add(edge.target_symbol)
                queue.append((edge.target_symbol, hop + 1))
    return result

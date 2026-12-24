"""Project-scoped knowledge store, 3-layer wiki cache, and proof ledger API routes."""
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from knowledge import ast_indexer, graph_store, store
from lib.db import get_db
from lib.exceptions import ValidationFailed
from services import projects

router = APIRouter(tags=["knowledge"])
_knowledge_router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
_project_knowledge_router = APIRouter(prefix="/api/projects/{project_id}/knowledge", tags=["knowledge"])
_project_aide_router = APIRouter(prefix="/api/projects/{project_id}", tags=["knowledge"])


class KnowledgeRecordOut(BaseModel):
    """Serialized knowledge record."""

    id: str
    project_id: str
    kind: str
    title: str
    content: str
    source_task_id: str | None = None
    source_path: str | None = None
    source_links: list[dict[str, Any]] = Field(default_factory=list)
    content_hash: str
    created_at: str | None = None
    updated_at: str | None = None
    score: float | None = None
    truncated: bool | None = None


class KnowledgeSearchOut(BaseModel):
    """Search response scoped to a single project and token budget."""

    project_id: str
    query: str
    token_budget: int
    items: list[KnowledgeRecordOut]


class IndexKnowledgeIn(BaseModel):
    """Request body for indexing a knowledge record."""

    project_id: str = Field(min_length=1, max_length=64)
    kind: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=1, max_length=240)
    content: str = Field(min_length=1)
    source_task_id: str | None = Field(default=None, max_length=64)
    source_path: str | None = Field(default=None, max_length=500)


class WriteFindingIn(BaseModel):
    """Request body for recording a task finding."""

    project_id: str = Field(min_length=1, max_length=64)
    task_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=240)
    content: str = Field(min_length=1)
    source_path: str | None = Field(default=None, max_length=500)
    kind: str = Field(default="finding", min_length=1, max_length=32)


class ConsolidateIn(BaseModel):
    """Request body for consolidating duplicate records in a project."""

    project_id: str = Field(min_length=1, max_length=64)


class ConsolidateOut(BaseModel):
    """Summary of duplicate consolidation."""

    project_id: str
    merged_groups: int
    removed_count: int


class GraphNodeOut(BaseModel):
    """AST symbol node scoped to a single project."""

    project_id: str
    symbol: str
    name: str
    kind: str
    file_path: str
    lineno: int
    end_lineno: int | None = None


class GraphEdgeOut(BaseModel):
    """AST import or call edge scoped to a single project."""

    project_id: str
    source: str
    target: str
    kind: str
    file_path: str
    lineno: int


class CodeGraphOut(BaseModel):
    """Project-scoped AST symbol and call/import graph response."""

    project_id: str
    symbol: str | None = None
    depth: int
    nodes: list[GraphNodeOut]
    edges: list[GraphEdgeOut]
    total_nodes: int
    total_edges: int


class WikiQueryIn(BaseModel):
    """Request body for querying the 3-layer project wiki."""

    question: str | None = Field(default=None, min_length=1, max_length=2000)
    query: str | None = Field(default=None, min_length=1, max_length=2000)


class WikiOverviewOut(BaseModel):
    """3-layer wiki overview and Valkey cache status."""

    model_config = ConfigDict(extra="allow")

    project_id: str
    cache_hit: bool = False
    layers: dict[str, Any] = Field(default_factory=dict)


class WikiQueryOut(BaseModel):
    """Wiki query answer with ranked source citations and Valkey cache metadata."""

    model_config = ConfigDict(extra="allow")

    project_id: str
    question: str
    answer: str
    sources: list[dict[str, Any]] = Field(default_factory=list)
    cache_hit: bool = False


class WikiAuditOut(BaseModel):
    """Wiki consistency audit report for broken links, stale claims, and contradictions."""

    model_config = ConfigDict(extra="allow")

    project_id: str
    healthy: bool
    broken_refs: list[dict[str, Any]] = Field(default_factory=list)
    stale_claims: list[dict[str, Any]] = Field(default_factory=list)
    contradictions: list[dict[str, Any]] = Field(default_factory=list)


class LedgerListOut(BaseModel):
    """Project proof ledger summary and entry list."""

    model_config = ConfigDict(extra="allow")

    project_id: str
    entries: list[dict[str, Any]] = Field(default_factory=list)
    total: int = 0
    verified_count: int = 0
    stale_count: int = 0


class LedgerVerifyIn(BaseModel):
    """Request body for hashing and verifying a proof ledger entry."""

    entry_id: str = Field(min_length=1, max_length=128)
    file_paths: list[str] = Field(min_length=1, max_length=500)
    note: str = Field(default="", max_length=1000)


class LedgerVerifyOut(BaseModel):
    """Verified proof ledger entry with combined SHA-256."""

    model_config = ConfigDict(extra="allow")

    project_id: str
    entry_id: str
    status: str
    combined_sha256: str = ""
    file_paths: list[str] = Field(default_factory=list)


@_knowledge_router.get(
    "/search",
    response_model=KnowledgeSearchOut,
    summary="Search project-scoped knowledge truncated to a token budget",
)
def search_knowledge(
    project_id: str = Query(min_length=1, max_length=64),
    query: str = Query(default=""),
    token_budget: int = Query(default=2000, ge=1, le=32000),
    limit: int = Query(default=10, ge=1, le=50),
    kind: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Search indexed knowledge strictly within the caller's project."""
    items = store.search_knowledge(
        db,
        project_id=project_id,
        query=query,
        token_budget=token_budget,
        limit=limit,
        kind=kind,
    )
    return {
        "project_id": project_id,
        "query": query,
        "token_budget": token_budget,
        "items": items,
    }


@_knowledge_router.post(
    "/findings",
    status_code=201,
    response_model=KnowledgeRecordOut,
    summary="Write a task finding into the project knowledge store",
)
def write_finding(body: WriteFindingIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Persist a task finding with source task ID and timestamp."""
    record = store.write_task_finding(
        db,
        project_id=body.project_id,
        task_id=body.task_id,
        title=body.title,
        content=body.content,
        source_path=body.source_path,
        kind=body.kind,
    )
    return store.serialize_record(record)


@_knowledge_router.post(
    "/index",
    status_code=201,
    response_model=KnowledgeRecordOut,
    summary="Index a repository file, document, decision, defect, or test result",
)
def index_knowledge(body: IndexKnowledgeIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Index or update a knowledge record scoped to a project."""
    record = store.index_record(
        db,
        project_id=body.project_id,
        kind=body.kind,
        title=body.title,
        content=body.content,
        source_task_id=body.source_task_id,
        source_path=body.source_path,
    )
    return store.serialize_record(record)


@_knowledge_router.post(
    "/consolidate",
    response_model=ConsolidateOut,
    summary="Consolidate duplicate knowledge records within a project",
)
def consolidate_knowledge(body: ConsolidateIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Merge duplicate knowledge records while keeping all source links."""
    return store.consolidate_duplicates(db, project_id=body.project_id)


@_knowledge_router.get(
    "/{record_id}",
    response_model=KnowledgeRecordOut,
    summary="Get a single knowledge record scoped to a project",
)
def get_knowledge_entry(
    record_id: str,
    project_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retrieve one knowledge record strictly within project_id."""
    record = store.get_record(db, project_id=project_id, record_id=record_id)
    return store.serialize_record(record)


@_project_knowledge_router.get(
    "/graph",
    response_model=CodeGraphOut,
    summary="Query the project-scoped AST symbol and call/import graph",
)
def get_project_knowledge_graph(
    project_id: str,
    symbol: str | None = Query(default=None, max_length=240),
    depth: int = Query(default=1, ge=0, le=5),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return AST symbol nodes and call/import edges strictly for project_id."""
    project = projects.get(db, project_id)
    graph = ast_indexer.index_project_directory(project.root_path, project_id=project.id)
    if symbol and symbol.strip():
        result = ast_indexer.query_graph_neighbors(
            graph,
            project_id=project.id,
            symbol=symbol.strip(),
            depth=depth,
        )
        nodes = [*result["matched_nodes"], *result["neighbor_nodes"]]
        edges = result["edges"]
        queried_symbol: str | None = result["symbol"]
    else:
        nodes = graph["nodes"]
        edges = graph["edges"]
        queried_symbol = None
    return {
        "project_id": project.id,
        "symbol": queried_symbol,
        "depth": depth,
        "nodes": nodes,
        "edges": edges,
        "total_nodes": len(nodes),
        "total_edges": len(edges),
    }


def _load_wiki_cache() -> Any:
    try:
        from services import wiki_cache
    except ImportError:
        return None
    return wiki_cache


def _load_proof_ledger() -> Any:
    try:
        from services import proof_ledger
    except ImportError:
        return None
    return proof_ledger


@_project_aide_router.get(
    "/wiki",
    response_model=WikiOverviewOut,
    summary="Return the 3-layer project wiki overview via Valkey hot cache",
)
def get_project_wiki(project_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return raw sources, compiled wiki pages, and schema index for project_id."""
    projects.get(db, project_id)
    service = _load_wiki_cache()
    if service is None:
        return {"project_id": project_id, "cache_hit": False, "layers": {}}
    return service.get_wiki_overview(db, project_id)


@_project_aide_router.post(
    "/wiki/query",
    response_model=WikiQueryOut,
    summary="Query the 3-layer project wiki and DB knowledge via Valkey cache",
)
def query_project_wiki(
    project_id: str,
    body: WikiQueryIn,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Search compiled wiki pages and knowledge records for an answer with citations."""
    projects.get(db, project_id)
    question = (body.question or body.query or "").strip()
    if not question:
        raise ValidationFailed("question is required", field="question")
    service = _load_wiki_cache()
    if service is None:
        return {
            "project_id": project_id,
            "question": question,
            "answer": "",
            "sources": [],
            "cache_hit": False,
        }
    return service.query_wiki(db, project_id, question)


@_project_aide_router.post(
    "/wiki/audit",
    response_model=WikiAuditOut,
    summary="Audit project wiki pages for broken links, stale claims, and contradictions",
)
def audit_project_wiki(project_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Run consistency, broken-link, and contradiction checks over project wiki artifacts."""
    projects.get(db, project_id)
    service = _load_wiki_cache()
    if service is None:
        return {
            "project_id": project_id,
            "healthy": True,
            "broken_refs": [],
            "stale_claims": [],
            "contradictions": [],
        }
    return service.audit_wiki(db, project_id)


@_project_aide_router.get(
    "/ledger",
    response_model=LedgerListOut,
    summary="List proof ledger entries and staleness status for a project",
)
def get_project_ledger(project_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return verify/ledger.tsv proof entries and drift detection results."""
    projects.get(db, project_id)
    service = _load_proof_ledger()
    if service is None:
        return {"project_id": project_id, "entries": [], "total": 0, "verified_count": 0, "stale_count": 0}
    return service.list_ledger(db, project_id)


@_project_aide_router.post(
    "/ledger/verify",
    response_model=LedgerVerifyOut,
    summary="Hash target files and record a verified proof ledger entry",
)
def verify_project_ledger(
    project_id: str,
    body: LedgerVerifyIn,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute SHA-256 digests and record a verified entry in the proof ledger."""
    projects.get(db, project_id)
    service = _load_proof_ledger()
    if service is None:
        return {
            "project_id": project_id,
            "entry_id": body.entry_id,
            "status": "pending",
            "combined_sha256": "",
            "file_paths": body.file_paths,
        }
    return service.verify_entry(db, project_id, body.entry_id, body.file_paths, body.note)


class GraphIndexFileIn(BaseModel):
    """Payload for incrementally indexing a Python file."""
    file_path: str = Field(min_length=1, max_length=500)
    source_text: str = Field(max_length=500_000)

class GraphIndexFileOut(BaseModel):
    """Outcome of an incremental code-graph index operation."""
    skipped: bool
    file_sha256: str
    nodes: int
    edges: int
    error: str | None = None

class GraphSearchHitOut(BaseModel):
    """Ranked BM25 symbol search hit."""
    symbol: str
    kind: str
    file_path: str
    line: int
    score: float

@_project_knowledge_router.post("/graph/index-file", response_model=GraphIndexFileOut,
                                summary="Incrementally index a Python file into the persisted code graph")
def index_code_graph_file(project_id: str, body: GraphIndexFileIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Hash and persist AST symbols and edges for one file, skipping if unchanged."""
    projects.get(db, project_id)
    return graph_store.upsert_file_graph(db, project_id=project_id, file_path=body.file_path, source_text=body.source_text)

@_project_knowledge_router.get("/graph/search", response_model=list[GraphSearchHitOut],
                               summary="Search persisted code-graph symbols using BM25 ranking")
def search_code_graph(project_id: str, q: str = Query(min_length=1, max_length=200),
                      limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Return project-scoped symbols ranked by deterministic BM25 score."""
    projects.get(db, project_id)
    return graph_store.search_symbols_bm25(db, project_id=project_id, query=q, limit=limit)


router.include_router(_knowledge_router)
router.include_router(_project_knowledge_router)
router.include_router(_project_aide_router)

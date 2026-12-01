"""Project-scoped knowledge store API routes: search, findings, indexing, consolidation."""
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from knowledge import ast_indexer, store
from lib.db import get_db
from services import projects

router = APIRouter(tags=["knowledge"])
_knowledge_router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
_project_knowledge_router = APIRouter(prefix="/api/projects/{project_id}/knowledge", tags=["knowledge"])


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


router.include_router(_knowledge_router)
router.include_router(_project_knowledge_router)

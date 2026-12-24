"""Runner federation fleet control and signed audit evidence export routes."""
from __future__ import annotations

from datetime import datetime
import math
from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from audit import evidence
from audit.exporter import AuditExportManifest, export_audit_bundle
from lib.db import get_db
from lib.exceptions import NotFoundError
from lib.timeutil import utcnow
from models.run import Runner
from scheduler.federation import VALID_STATUSES, FederationRegistry, RunnerNode
from scheduler.federation_bind import select_runner_node
from services import audit

router = APIRouter(tags=["federation", "audit"])

_registry = FederationRegistry()


def get_registry() -> FederationRegistry:
    """Return the shared runner federation registry instance."""
    return _registry


class RunnerNodeOut(BaseModel):
    """Capability and live health snapshot for a single federated runner node."""

    node_id: str
    arch: str
    gpu: bool
    tags: list[str]
    max_sandboxes: int
    active_sandboxes: int
    status: str
    healthy: bool
    has_capacity: bool
    load_ratio: float | None
    last_heartbeat: str
    cpu_percent: int | None = None
    memory_percent: int | None = None


class RunnerHeartbeatIn(BaseModel):
    """Heartbeat payload sent by a federated runner node to refresh registry state."""

    node_id: str = Field(min_length=1, max_length=64)
    hostname: str = Field(default="", max_length=120)
    arch: str = Field(default="x86_64", min_length=1, max_length=32)
    gpu: bool = False
    tags: list[str] = Field(default_factory=list, max_length=32)
    max_sandboxes: int = Field(default=1, ge=0, le=512)
    active_sandboxes: int = Field(default=0, ge=0, le=512)
    cpu_percent: int | None = Field(default=None, ge=0, le=100)
    memory_percent: int | None = Field(default=None, ge=0, le=100)
    cline_version: str = Field(default="", max_length=40)


class RunnerFleetOut(BaseModel):
    """Fleet-wide summary and per-node capability/health status list."""

    total_nodes: int
    ready_nodes: int
    draining_nodes: int
    offline_nodes: int
    total_capacity: int
    active_sandboxes: int
    nodes: list[RunnerNodeOut]


class AuditExportIn(BaseModel):
    """Filter and format parameters for exporting a signed audit evidence bundle."""

    format: str = Field(default="jsonl", pattern="^(jsonl|csv)$")
    project_id: str | None = Field(default=None, max_length=64)
    actor: str | None = Field(default=None, max_length=120)
    action: str | None = Field(default=None, max_length=120)
    since: datetime | None = None
    until: datetime | None = None


class EvidenceBundleOut(BaseModel):
    """Signed integrity envelope describing an exported audit evidence bundle."""

    sha256: str
    hmac_sha256: str | None
    signed: bool
    record_count: int
    format: str
    exported_at: str
    filters: dict[str, str | None]


class AuditExportPostOut(BaseModel):
    """Response payload for POST /api/audit/export with manifest, evidence, and data."""

    format: str
    sha256: str
    record_count: int
    hmac_sha256: str | None
    signed: bool
    manifest: AuditExportManifest
    evidence: EvidenceBundleOut
    content: str


def _actor(request: Request) -> str | None:
    return getattr(request.state, "user_id", None)


def _node_view(node: RunnerNode, row: Runner | None = None) -> dict[str, Any]:
    ratio = node.load_ratio
    return {
        "node_id": node.node_id,
        "arch": node.arch,
        "gpu": node.gpu,
        "tags": sorted(node.tags),
        "max_sandboxes": node.max_sandboxes,
        "active_sandboxes": node.active_sandboxes,
        "status": node.status,
        "healthy": node.status == "ready",
        "has_capacity": node.has_capacity,
        "load_ratio": round(ratio, 4) if math.isfinite(ratio) else None,
        "last_heartbeat": node.last_heartbeat.isoformat(),
        "cpu_percent": row.cpu_percent if row is not None else None,
        "memory_percent": row.memory_percent if row is not None else None,
    }


def _hydrate_registry_from_db(db: Session) -> dict[str, Runner]:
    """Load persisted Runner rows into the in-memory federation registry."""
    rows = db.query(Runner).all()
    by_id: dict[str, Runner] = {}
    for row in rows:
        status = row.status if row.status in VALID_STATUSES else "ready"
        _registry.register_node(
            node_id=row.id,
            arch=row.arch or "x86_64",
            gpu=bool(row.gpu),
            tags=list(row.tags or []),
            max_sandboxes=max(0, int(row.slots or 0)),
            active_sandboxes=max(0, int(row.busy or 0)),
            status=status,  # type: ignore[arg-type]
            last_heartbeat=row.last_seen,
        )
        by_id[row.id] = row
    return by_id


def _persist_runner_status(db: Session, node_id: str, status: str) -> Runner | None:
    row = db.get(Runner, node_id)
    if row is not None:
        row.status = status
        db.commit()
        db.refresh(row)
    return row


def _matches_fleet_filter(
    node: RunnerNode,
    arch: str | None,
    gpu: bool | None,
    status: str | None,
    tag: str | None,
) -> bool:
    if arch is not None and node.arch != arch:
        return False
    if gpu is not None and node.gpu is not gpu:
        return False
    if status is not None and node.status != status:
        return False
    if tag is not None and tag not in node.tags:
        return False
    return True


def _collect_audit_records(db: Session, body: AuditExportIn) -> list[dict[str, Any]]:
    if body.actor is None and body.action is None:
        return evidence.collect(db, body.project_id, body.since, body.until)
    rows: list[dict[str, Any]] = []
    before_id: int | None = None
    while len(rows) < evidence.MAX_EXPORT_ROWS:
        page = audit.query(
            db,
            actor=body.actor,
            project_id=body.project_id,
            action=body.action,
            since=body.since,
            until=body.until,
            before_id=before_id,
            limit=audit.MAX_PAGE,
        )
        if not page:
            break
        rows.extend(audit.entry_json(row) for row in page)
        before_id = page[-1].id
    return sorted(rows[: evidence.MAX_EXPORT_ROWS], key=lambda item: item["id"])


@router.get(
    "/api/runners/select",
    response_model=RunnerNodeOut | None,
    summary="Select the least-loaded ready runner matching capability filters",
)
def select_best_runner(
    arch: str | None = None,
    gpu: bool = False,
    tag: list[str] = Query(default_factory=list),
    db: Session = Depends(get_db),
) -> dict[str, Any] | None:
    """Return the best eligible persisted runner node, or null when none qualify."""
    node = select_runner_node(
        db,
        required_arch=arch,
        requires_gpu=gpu,
        required_tags=tag or None,
    )
    if node is None:
        return None
    row = db.get(Runner, node.node_id)
    return _node_view(node, row)


@router.get(
    "/api/runners/fleet",
    response_model=RunnerFleetOut,
    summary="List registered runner nodes with capability and health status",
)
def list_runner_fleet(
    arch: str | None = None,
    gpu: bool | None = None,
    status: str | None = Query(default=None, pattern="^(ready|draining|offline)$"),
    tag: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return registered runner nodes and aggregate fleet health and capacity counts."""
    rows_by_id = _hydrate_registry_from_db(db)
    _registry.sweep_stale_nodes()
    matched = [
        node
        for node in sorted(_registry.list_nodes(), key=lambda item: item.node_id)
        if _matches_fleet_filter(node, arch, gpu, status, tag)
    ]
    return {
        "total_nodes": len(matched),
        "ready_nodes": sum(1 for n in matched if n.status == "ready"),
        "draining_nodes": sum(1 for n in matched if n.status == "draining"),
        "offline_nodes": sum(1 for n in matched if n.status == "offline"),
        "total_capacity": sum(n.max_sandboxes for n in matched),
        "active_sandboxes": sum(n.active_sandboxes for n in matched),
        "nodes": [_node_view(node, rows_by_id.get(node.node_id)) for node in matched],
    }


@router.post(
    "/api/runners/heartbeat",
    response_model=RunnerNodeOut,
    summary="Register or update a federated runner node heartbeat",
)
def runner_heartbeat(
    body: RunnerHeartbeatIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Persist runner node capabilities and telemetry while preserving drain status."""
    now = utcnow()
    row = db.get(Runner, body.node_id)
    if row is None:
        row = Runner(
            id=body.node_id,
            hostname=body.hostname,
            slots=body.max_sandboxes,
            busy=body.active_sandboxes,
            cline_version=body.cline_version,
            arch=body.arch,
            gpu=body.gpu,
            tags=sorted(set(body.tags)),
            status="ready",
            cpu_percent=body.cpu_percent,
            memory_percent=body.memory_percent,
            last_seen=now,
        )
        db.add(row)
    else:
        row.hostname = body.hostname or row.hostname
        row.slots = body.max_sandboxes
        row.busy = body.active_sandboxes
        row.cline_version = body.cline_version or row.cline_version
        row.arch = body.arch
        row.gpu = body.gpu
        row.tags = sorted(set(body.tags))
        row.cpu_percent = body.cpu_percent
        row.memory_percent = body.memory_percent
        row.last_seen = now
    db.commit()
    db.refresh(row)

    preserved_status = row.status if row.status in VALID_STATUSES else "ready"
    node = _registry.register_node(
        node_id=row.id,
        arch=row.arch,
        gpu=row.gpu,
        tags=list(row.tags or []),
        max_sandboxes=row.slots,
        active_sandboxes=row.busy,
        status=preserved_status,  # type: ignore[arg-type]
        last_heartbeat=row.last_seen,
    )
    audit.record("runner.heartbeat", actor_user_id=_actor(request), target=row.id)
    return _node_view(node, row)


@router.post(
    "/api/runners/{node_id}/drain",
    response_model=RunnerNodeOut,
    summary="Place a runner node into draining mode",
)
def drain_runner_node(
    node_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cordon a runner node so no new sandboxes are scheduled onto it."""
    _hydrate_registry_from_db(db)
    try:
        node = _registry.drain_node(node_id)
    except KeyError as exc:
        raise NotFoundError(f"Runner node '{node_id}' not found", field="node_id") from exc
    row = _persist_runner_status(db, node_id, "draining")
    audit.record("runner.drain", actor_user_id=_actor(request), target=node_id)
    return _node_view(node, row)


@router.post(
    "/api/runners/{node_id}/uncordon",
    response_model=RunnerNodeOut,
    summary="Uncordon a runner node back to ready status",
)
def uncordon_runner_node(
    node_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Restore a drained or offline runner node to ready scheduling status."""
    _hydrate_registry_from_db(db)
    try:
        node = _registry.uncordon_node(node_id)
    except KeyError as exc:
        raise NotFoundError(f"Runner node '{node_id}' not found", field="node_id") from exc
    row = _persist_runner_status(db, node_id, "ready")
    audit.record("runner.uncordon", actor_user_id=_actor(request), target=node_id)
    return _node_view(node, row)


@router.post(
    "/api/audit/export",
    response_model=AuditExportPostOut,
    summary="Export a signed JSONL or CSV audit and evidence bundle",
)
def export_signed_audit_bundle(
    request: Request,
    body: AuditExportIn = Body(default_factory=AuditExportIn),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Export deterministic JSONL or CSV audit records paired with a signed evidence bundle."""
    records = _collect_audit_records(db, body)
    bundle = export_audit_bundle(records, fmt=body.format)
    signature = evidence.sign_digest(bundle.sha256)
    manifest = bundle.manifest()
    exported_at = utcnow().isoformat()
    filters = {
        "project_id": body.project_id,
        "actor": body.actor,
        "action": body.action,
        "since": body.since.isoformat() if body.since else None,
        "until": body.until.isoformat() if body.until else None,
    }
    audit.record(
        "audit.export",
        actor_user_id=_actor(request),
        project_id=body.project_id,
        target=body.format,
    )
    return {
        "format": bundle.format,
        "sha256": bundle.sha256,
        "record_count": bundle.record_count,
        "hmac_sha256": signature,
        "signed": signature is not None,
        "manifest": manifest.model_dump(),
        "evidence": {
            "sha256": bundle.sha256,
            "hmac_sha256": signature,
            "signed": signature is not None,
            "record_count": bundle.record_count,
            "format": bundle.format,
            "exported_at": exported_at,
            "filters": filters,
        },
        "content": bundle.data.decode("utf-8"),
    }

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
from scheduler.federation import FederationRegistry, RunnerNode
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


def _node_view(node: RunnerNode) -> dict[str, Any]:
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
    }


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
    "/api/runners/fleet",
    response_model=RunnerFleetOut,
    summary="List registered runner nodes with capability and health status",
)
def list_runner_fleet(
    arch: str | None = None,
    gpu: bool | None = None,
    status: str | None = Query(default=None, pattern="^(ready|draining|offline)$"),
    tag: str | None = None,
) -> dict[str, Any]:
    """Return registered runner nodes and aggregate fleet health and capacity counts."""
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
        "nodes": [_node_view(node) for node in matched],
    }


@router.post(
    "/api/runners/{node_id}/drain",
    response_model=RunnerNodeOut,
    summary="Place a runner node into draining mode",
)
def drain_runner_node(node_id: str, request: Request) -> dict[str, Any]:
    """Cordon a runner node so no new sandboxes are scheduled onto it."""
    try:
        node = _registry.drain_node(node_id)
    except KeyError as exc:
        raise NotFoundError(f"Runner node '{node_id}' not found", field="node_id") from exc
    audit.record("runner.drain", actor_user_id=_actor(request), target=node_id)
    return _node_view(node)


@router.post(
    "/api/runners/{node_id}/uncordon",
    response_model=RunnerNodeOut,
    summary="Uncordon a runner node back to ready status",
)
def uncordon_runner_node(node_id: str, request: Request) -> dict[str, Any]:
    """Restore a drained or offline runner node to ready scheduling status."""
    try:
        node = _registry.uncordon_node(node_id)
    except KeyError as exc:
        raise NotFoundError(f"Runner node '{node_id}' not found", field="node_id") from exc
    audit.record("runner.uncordon", actor_user_id=_actor(request), target=node_id)
    return _node_view(node)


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

"""DB-backed runner node selection and slot reservation for capability-aware scheduling (15.3b)."""
from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.timeutil import utcnow
from models.run import Runner
from scheduler.federation import VALID_STATUSES, FederationRegistry, RunnerNode

DEFAULT_HEARTBEAT_TIMEOUT_SECONDS = 120.0


def build_registry_from_db(
    db: Session,
    *,
    heartbeat_timeout_seconds: float = DEFAULT_HEARTBEAT_TIMEOUT_SECONDS,
) -> FederationRegistry:
    """Hydrate a fresh FederationRegistry from persisted Runner rows."""
    registry = FederationRegistry(heartbeat_timeout_seconds=heartbeat_timeout_seconds)
    for row in db.scalars(select(Runner)).all():
        status = row.status if row.status in VALID_STATUSES else "ready"
        registry.register_node(
            node_id=row.id,
            arch=row.arch or "x86_64",
            gpu=bool(row.gpu),
            tags=list(row.tags or []),
            max_sandboxes=max(0, int(row.slots or 0)),
            active_sandboxes=max(0, int(row.busy or 0)),
            status=status,  # type: ignore[arg-type]
            last_heartbeat=row.last_seen,
        )
    registry.sweep_stale_nodes()
    return registry


def select_runner_node(
    db: Session,
    *,
    required_arch: str | None = None,
    requires_gpu: bool = False,
    required_tags: Iterable[str] | None = None,
    heartbeat_timeout_seconds: float = DEFAULT_HEARTBEAT_TIMEOUT_SECONDS,
) -> RunnerNode | None:
    """Select the least-loaded ready persisted runner matching capability requirements."""
    registry = build_registry_from_db(db, heartbeat_timeout_seconds=heartbeat_timeout_seconds)
    return registry.select_node(required_arch, requires_gpu, required_tags)


def reserve_runner_slot(db: Session, node_id: str) -> Runner | None:
    """Atomically increment busy count for a ready runner with spare capacity."""
    row = db.scalar(select(Runner).where(Runner.id == node_id).with_for_update())
    if row is None or row.status != "ready":
        return None
    if int(row.busy or 0) >= int(row.slots or 0):
        return None
    cutoff = utcnow() - timedelta(seconds=DEFAULT_HEARTBEAT_TIMEOUT_SECONDS)
    if row.last_seen is not None and row.last_seen < cutoff:
        return None
    row.busy = int(row.busy or 0) + 1
    db.commit()
    db.refresh(row)
    return row


def release_runner_slot(db: Session, node_id: str) -> Runner | None:
    """Decrement busy count for a runner without going below zero."""
    row = db.scalar(select(Runner).where(Runner.id == node_id).with_for_update())
    if row is None:
        return None
    row.busy = max(0, int(row.busy or 0) - 1)
    db.commit()
    db.refresh(row)
    return row

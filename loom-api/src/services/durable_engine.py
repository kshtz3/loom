"""Three-table durable execution engine: mission_runs CAS, mission_events seq, execution_outbox."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lib.exceptions import ConflictError, NotFoundError
from lib.timeutil import iso, utcnow
from models.durable import ExecutionOutbox, MissionEvent, MissionRun
from services.event_bus import classify_stream

MAX_BATCH_LIMIT = 500


def _canonical_json(value: dict[str, Any] | None) -> str:
    return json.dumps(value or {}, sort_keys=True, separators=(",", ":"))


def _payload_digest(payload: dict[str, Any] | None) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _supports_skip_locked(db: Session) -> bool:
    bind = db.get_bind()
    return bind is not None and bind.dialect.name != "sqlite"


def create_mission_run(
    db: Session,
    mission_id: str,
    project_id: str,
    run_id: str | None = None,
    status: str = "pending",
    policy_hash: str = "",
    budget_ceiling_usd: float | None = None,
    approval_deadline: datetime | None = None,
) -> MissionRun:
    """Create a durable MissionRun starting at version 1 within the caller's transaction."""
    now = utcnow()
    row = MissionRun(
        id=(run_id or f"mr_{uuid.uuid4().hex[:16]}")[:32],
        mission_id=mission_id,
        project_id=project_id,
        status=status[:24],
        version=1,
        policy_hash=policy_hash[:128],
        budget_ceiling_usd=budget_ceiling_usd,
        approval_deadline=approval_deadline,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.flush()
    return row


def transition_mission_run(
    db: Session,
    run_id: str,
    expected_version: int,
    expected_status: str,
    next_status: str,
) -> MissionRun:
    """Atomically transition a MissionRun using optimistic version and status CAS."""
    stmt = (
        update(MissionRun)
        .where(
            MissionRun.id == run_id,
            MissionRun.version == expected_version,
            MissionRun.status == expected_status,
        )
        .values(
            status=next_status[:24],
            version=MissionRun.version + 1,
            updated_at=utcnow(),
        )
        .execution_options(synchronize_session=False)
    )
    result = db.execute(stmt)
    if result.rowcount != 1:
        existing = db.scalar(
            select(MissionRun)
            .where(MissionRun.id == run_id)
            .execution_options(populate_existing=True)
        )
        if existing is None:
            raise NotFoundError(f"mission run {run_id} not found", field="run_id")
        raise ConflictError(
            f"mission run {run_id} expected status={expected_status!r} version={expected_version}, "
            f"found status={existing.status!r} version={existing.version}",
            field="version",
        )
    db.flush()
    updated = db.scalar(
        select(MissionRun)
        .where(MissionRun.id == run_id)
        .execution_options(populate_existing=True)
    )
    if updated is None:
        raise NotFoundError(f"mission run {run_id} not found", field="run_id")
    return updated


def append_mission_event(
    db: Session,
    run_id: str,
    event_type: str,
    payload: dict[str, Any] | None = None,
    fingerprint: str = "",
) -> MissionEvent:
    """Append an event with gapless per-run seq and fingerprint deduplication/conflict detection."""
    run_query = select(MissionRun).where(MissionRun.id == run_id)
    if _supports_skip_locked(db):
        run_query = run_query.with_for_update()
    run = db.scalar(run_query)
    if run is None:
        raise NotFoundError(f"mission run {run_id} not found", field="run_id")

    stored_payload = dict(payload or {})
    stored_payload["event_type"] = event_type
    clean_fp = fingerprint[:128]

    if clean_fp:
        existing = db.scalar(
            select(MissionEvent).where(
                MissionEvent.run_id == run_id,
                MissionEvent.fingerprint == clean_fp,
            )
        )
        if existing is not None:
            if _canonical_json(existing.payload_json) == _canonical_json(stored_payload):
                return existing
            raise ConflictError(
                f"mission event fingerprint {clean_fp!r} conflicts with seq={existing.seq}",
                field="fingerprint",
            )

    max_seq = db.scalar(
        select(func.coalesce(func.max(MissionEvent.seq), 0)).where(MissionEvent.run_id == run_id)
    )
    event = MissionEvent(
        event_id=f"mev_{uuid.uuid4().hex}",
        run_id=run_id,
        seq=int(max_seq or 0) + 1,
        fingerprint=clean_fp,
        payload_json=stored_payload,
        created_at=utcnow(),
    )
    db.add(event)
    db.flush()
    return event


def enqueue_outbox(
    db: Session,
    run_id: str,
    action_key: str,
    payload: dict[str, Any] | None = None,
    digest: str = "",
) -> ExecutionOutbox:
    """Insert an idempotent outbox item keyed by action_key within the caller's transaction."""
    if db.get(MissionRun, run_id) is None:
        raise NotFoundError(f"mission run {run_id} not found", field="run_id")

    key = action_key[:128]
    effective_digest = (digest or _payload_digest(payload))[:128]
    existing = db.get(ExecutionOutbox, key)
    if existing is not None:
        if existing.run_id == run_id and existing.digest == effective_digest:
            return existing
        raise ConflictError(
            f"outbox action_key {key!r} already exists with different run_id or digest",
            field="action_key",
        )

    row = ExecutionOutbox(
        action_key=key,
        run_id=run_id,
        digest=effective_digest,
        status="pending",
        lease_owner=None,
        lease_expires_at=None,
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError as exc:
        found = db.get(ExecutionOutbox, key)
        if found is not None and found.run_id == run_id and found.digest == effective_digest:
            return found
        raise ConflictError(
            f"outbox action_key {key!r} conflicts with existing entry",
            field="action_key",
        ) from exc
    return row


def claim_outbox_batch(
    db: Session,
    worker_id: str,
    limit: int = 10,
    lease_seconds: int = 60,
    now: datetime | None = None,
) -> list[ExecutionOutbox]:
    """Claim pending or expired outbox rows via FOR UPDATE SKIP LOCKED (with SQLite fallback)."""
    if limit <= 0:
        return []
    current_now = now or utcnow()
    bounded = min(limit, MAX_BATCH_LIMIT)
    query = (
        select(ExecutionOutbox)
        .where(
            ExecutionOutbox.status == "pending",
            or_(
                ExecutionOutbox.lease_expires_at.is_(None),
                ExecutionOutbox.lease_expires_at <= current_now,
            ),
        )
        .order_by(ExecutionOutbox.created_at.asc(), ExecutionOutbox.action_key.asc())
        .limit(bounded)
    )
    if _supports_skip_locked(db):
        query = query.with_for_update(skip_locked=True)

    rows = list(db.scalars(query))
    lease_until = current_now + timedelta(seconds=max(1, lease_seconds))
    owner = worker_id[:120]
    for row in rows:
        row.lease_owner = owner
        row.lease_expires_at = lease_until
        row.updated_at = current_now
    db.flush()
    return rows


def complete_outbox(
    db: Session,
    action_key: str,
    worker_id: str | None = None,
) -> ExecutionOutbox:
    """Mark a leased outbox entry as completed, enforcing optional lease owner check."""
    row = db.get(ExecutionOutbox, action_key)
    if row is None:
        raise NotFoundError(f"outbox action {action_key} not found", field="action_key")
    if worker_id is not None and row.lease_owner is not None and row.lease_owner != worker_id:
        raise ConflictError(
            f"outbox action {action_key} is held by {row.lease_owner}",
            field="lease_owner",
        )
    if row.status == "completed":
        return row
    row.status = "completed"
    row.lease_expires_at = None
    row.updated_at = utcnow()
    db.flush()
    return row


def reclaim_expired_leases(db: Session, now: datetime | None = None) -> int:
    """Release expired outbox leases back to unclaimed pending state and return count."""
    current_now = now or utcnow()
    stmt = (
        update(ExecutionOutbox)
        .where(
            ExecutionOutbox.status == "pending",
            ExecutionOutbox.lease_expires_at.is_not(None),
            ExecutionOutbox.lease_expires_at <= current_now,
        )
        .values(
            lease_owner=None,
            lease_expires_at=None,
            updated_at=current_now,
        )
        .execution_options(synchronize_session="fetch")
    )
    result = db.execute(stmt)
    db.flush()
    return int(result.rowcount or 0)


def mission_event_envelope(event: MissionEvent, project_id: str | None) -> dict[str, Any]:
    """Convert a MissionEvent row into an SSE envelope keyed by numeric seq."""
    payload_data = dict(event.payload_json or {})
    event_type = str(payload_data.get("event_type") or "mission.event")
    occurred = iso(event.created_at)
    event_row = {
        "id": event.seq,
        "event_id": event.event_id,
        "run_id": event.run_id,
        "seq": event.seq,
        "fingerprint": event.fingerprint,
        "project_id": project_id,
        "kind": event_type,
        "ts": occurred,
        "data": payload_data,
    }
    return {
        "event_id": str(event.seq),
        "project_id": project_id,
        "type": event_type,
        "stream": classify_stream(event_type),
        "payload": {"type": "event", "event": event_row},
        "occurred_at": occurred,
    }


def replay_mission_events(
    db: Session,
    after_seq: int,
    projects: set[str] | None = None,
    run_id: str | None = None,
    limit: int = MAX_BATCH_LIMIT,
) -> list[dict[str, Any]]:
    """Return ordered mission event envelopes with seq > after_seq scoped to visible projects."""
    if projects is not None and not projects:
        return []
    query = (
        select(MissionEvent, MissionRun.project_id)
        .join(MissionRun, MissionEvent.run_id == MissionRun.id)
        .where(MissionEvent.seq > after_seq)
    )
    if projects is not None:
        query = query.where(MissionRun.project_id.in_(projects))
    if run_id is not None:
        query = query.where(MissionEvent.run_id == run_id)
    query = query.order_by(MissionEvent.seq.asc(), MissionEvent.created_at.asc()).limit(limit)
    rows = db.execute(query).all()
    return [mission_event_envelope(ev, proj_id) for ev, proj_id in rows]

"""Tests for DB-backed runner node selection and slot reservation (15.3b)."""
from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

from sqlalchemy import delete

from lib.db import SessionLocal
from lib.timeutil import utcnow
from models.run import Runner
from scheduler.federation_bind import (
    release_runner_slot,
    reserve_runner_slot,
    select_runner_node,
)


def test_select_reserve_and_release_persisted_runner_slots() -> None:
    prefix = f"fb{uuid4().hex[:6]}"
    cpu_id = f"{prefix}-cpu"
    gpu_id = f"{prefix}-gpu"
    drain_id = f"{prefix}-drain"
    stale_id = f"{prefix}-stale"
    now = utcnow()

    with SessionLocal() as db:
        try:
            db.add_all([
                Runner(id=cpu_id, arch="x86_64", gpu=False, tags=["linux"], slots=4, busy=0, status="ready", last_seen=now),
                Runner(id=gpu_id, arch="x86_64", gpu=True, tags=["linux", "cuda"], slots=2, busy=0, status="ready", last_seen=now),
                Runner(id=drain_id, arch="x86_64", gpu=True, tags=["cuda"], slots=4, busy=0, status="draining", last_seen=now),
                Runner(id=stale_id, arch="x86_64", gpu=True, tags=["cuda"], slots=4, busy=0, status="ready",
                       last_seen=now - timedelta(minutes=10)),
            ])
            db.commit()

            # GPU + cuda query skips draining and stale nodes and selects gpu_id.
            picked = select_runner_node(db, required_arch="x86_64", requires_gpu=True, required_tags=["cuda"])
            assert picked is not None and picked.node_id == gpu_id

            # Draining node refuses slot reservation.
            assert reserve_runner_slot(db, drain_id) is None

            # Reserve two slots on gpu_id; third reservation is refused at capacity.
            r1 = reserve_runner_slot(db, gpu_id)
            assert r1 is not None and r1.busy == 1
            r2 = reserve_runner_slot(db, gpu_id)
            assert r2 is not None and r2.busy == 2
            assert reserve_runner_slot(db, gpu_id) is None

            # Release one slot and confirm busy decrements cleanly.
            released = release_runner_slot(db, gpu_id)
            assert released is not None and released.busy == 1
        finally:
            db.execute(delete(Runner).where(Runner.id.like(f"{prefix}-%")))
            db.commit()

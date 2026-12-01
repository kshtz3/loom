"""Integration and unit tests for the 3-table durable execution engine and SSE Last-Event-ID replay."""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from lib.db import session_scope
from lib.exceptions import ConflictError, NotFoundError
from lib.timeutil import utcnow
from models.durable import ExecutionOutbox, MissionEvent, MissionRun
from models.project import Project
from models.work import Mission
from rbac.sessions import Principal
from routers.stream import stream_events
from services import durable_engine

PROJ_A = "dur-proj-a"
PROJ_B = "dur-proj-b"


def _cleanup(session) -> None:
    session.execute(delete(ExecutionOutbox).where(ExecutionOutbox.action_key.like("dur-%")))
    session.execute(delete(MissionEvent).where(MissionEvent.run_id.like("dur-%")))
    session.execute(delete(MissionRun).where(MissionRun.id.like("dur-%")))
    session.execute(delete(Mission).where(Mission.id.like("dur-%")))
    session.execute(delete(Project).where(Project.id.in_([PROJ_A, PROJ_B])))


@pytest.fixture
def db():
    """Provide a clean transactional session seeded with two isolated projects and missions."""
    with session_scope() as session:
        _cleanup(session)
        session.add(Project(id=PROJ_A, name="Durable A", root_path="/projects/dur-a", status="active"))
        session.add(Project(id=PROJ_B, name="Durable B", root_path="/projects/dur-b", status="active"))
        session.flush()
        session.add(Mission(id="dur-m1", project_id=PROJ_A, goal="Goal A", status="running"))
        session.add(Mission(id="dur-m2", project_id=PROJ_B, goal="Goal B", status="running"))
    with session_scope() as session:
        yield session
    with session_scope() as session:
        _cleanup(session)


def test_transition_mission_run_cas_and_conflict(db) -> None:
    run = durable_engine.create_mission_run(db, "dur-m1", PROJ_A, run_id="dur-run-cas", status="pending")
    assert run.version == 1

    updated = durable_engine.transition_mission_run(db, run.id, 1, "pending", "running")
    assert updated.status == "running"
    assert updated.version == 2

    with pytest.raises(ConflictError):
        durable_engine.transition_mission_run(db, run.id, 1, "pending", "running")

    with pytest.raises(ConflictError):
        durable_engine.transition_mission_run(db, run.id, 2, "pending", "completed")

    with pytest.raises(NotFoundError):
        durable_engine.transition_mission_run(db, "dur-missing", 1, "pending", "running")


def test_append_mission_event_gapless_seq_and_fingerprint_dedup(db) -> None:
    run1 = durable_engine.create_mission_run(db, "dur-m1", PROJ_A, run_id="dur-run-ev1")
    run2 = durable_engine.create_mission_run(db, "dur-m2", PROJ_B, run_id="dur-run-ev2")

    ev1 = durable_engine.append_mission_event(
        db, run1.id, "mission.started", {"step": "init"}, fingerprint="fp-init"
    )
    assert ev1.seq == 1

    # Same fingerprint and payload deduplicates without advancing seq.
    dup = durable_engine.append_mission_event(
        db, run1.id, "mission.started", {"step": "init"}, fingerprint="fp-init"
    )
    assert dup.event_id == ev1.event_id
    assert dup.seq == 1

    # Same fingerprint with different payload raises ConflictError without leaving a seq gap.
    with pytest.raises(ConflictError):
        durable_engine.append_mission_event(
            db, run1.id, "mission.started", {"step": "tampered"}, fingerprint="fp-init"
        )

    ev2 = durable_engine.append_mission_event(
        db, run1.id, "mission.step", {"step": "plan"}, fingerprint="fp-plan"
    )
    ev3 = durable_engine.append_mission_event(
        db, run1.id, "mission.done", {"ok": True}, fingerprint="fp-done"
    )
    other_run_ev = durable_engine.append_mission_event(
        db, run2.id, "mission.started", {"step": "init"}, fingerprint="fp-init"
    )

    assert [ev1.seq, ev2.seq, ev3.seq] == [1, 2, 3]
    assert other_run_ev.seq == 1


def test_same_transaction_rollback_covers_all_three_tables() -> None:
    with session_scope() as session:
        _cleanup(session)
        session.add(Project(id=PROJ_A, name="Durable A", root_path="/projects/dur-a", status="active"))
        session.flush()
        session.add(Mission(id="dur-m1", project_id=PROJ_A, goal="Goal A", status="running"))
        session.flush()
        durable_engine.create_mission_run(session, "dur-m1", PROJ_A, run_id="dur-run-tx")

    with session_scope() as session:
        durable_engine.transition_mission_run(session, "dur-run-tx", 1, "pending", "running")
        durable_engine.append_mission_event(session, "dur-run-tx", "mission.tx", {"x": 1}, "fp-tx")
        durable_engine.enqueue_outbox(session, "dur-run-tx", "dur-act-tx", {"op": "push"}, "dig-1")
        session.rollback()

    with session_scope() as session:
        run = session.get(MissionRun, "dur-run-tx")
        assert run is not None and run.status == "pending" and run.version == 1
        assert session.scalars(select(MissionEvent).where(MissionEvent.run_id == "dur-run-tx")).all() == []
        assert session.get(ExecutionOutbox, "dur-act-tx") is None
        _cleanup(session)


def test_outbox_action_key_idempotency_and_claim_complete(db) -> None:
    run = durable_engine.create_mission_run(db, "dur-m1", PROJ_A, run_id="dur-run-ob")

    first = durable_engine.enqueue_outbox(db, run.id, "dur-act-1", {"tool": "git"}, "digest-a")
    again = durable_engine.enqueue_outbox(db, run.id, "dur-act-1", {"tool": "git"}, "digest-a")
    assert first.action_key == again.action_key
    assert len(list(db.scalars(select(ExecutionOutbox).where(ExecutionOutbox.run_id == run.id)))) == 1

    with pytest.raises(ConflictError):
        durable_engine.enqueue_outbox(db, run.id, "dur-act-1", {"tool": "git"}, "digest-different")

    durable_engine.enqueue_outbox(db, run.id, "dur-act-2", {"tool": "test"}, "digest-b")
    now = utcnow()
    claimed = durable_engine.claim_outbox_batch(db, "worker-1", limit=1, lease_seconds=30, now=now)
    assert len(claimed) == 1
    assert claimed[0].action_key == "dur-act-1"
    assert claimed[0].lease_owner == "worker-1"

    # Second worker only gets the remaining unclaimed item, never the active lease.
    claimed_two = durable_engine.claim_outbox_batch(db, "worker-2", limit=5, lease_seconds=30, now=now)
    assert [row.action_key for row in claimed_two] == ["dur-act-2"]

    with pytest.raises(ConflictError):
        durable_engine.complete_outbox(db, "dur-act-1", worker_id="worker-2")

    done = durable_engine.complete_outbox(db, "dur-act-1", worker_id="worker-1")
    assert done.status == "completed"
    assert done.lease_expires_at is None


def test_outbox_lease_expiry_reclaim_and_recovery(db) -> None:
    run = durable_engine.create_mission_run(db, "dur-m1", PROJ_A, run_id="dur-run-lease")
    durable_engine.enqueue_outbox(db, run.id, "dur-act-crash", {"step": "deploy"}, "dig-crash")

    t0 = utcnow()
    claimed = durable_engine.claim_outbox_batch(db, "worker-crashed", limit=5, lease_seconds=10, now=t0)
    assert [r.action_key for r in claimed] == ["dur-act-crash"]

    # Before expiry, nothing is reclaimed and another worker gets nothing.
    assert durable_engine.reclaim_expired_leases(db, now=t0 + timedelta(seconds=5)) == 0
    assert durable_engine.claim_outbox_batch(db, "worker-recovery", limit=5, lease_seconds=10, now=t0 + timedelta(seconds=5)) == []

    # After expiry, reclaim releases the lease and recovery worker claims and completes it once.
    reclaimed = durable_engine.reclaim_expired_leases(db, now=t0 + timedelta(seconds=15))
    assert reclaimed == 1

    refreshed = db.get(ExecutionOutbox, "dur-act-crash")
    assert refreshed is not None and refreshed.lease_owner is None and refreshed.lease_expires_at is None

    recovered = durable_engine.claim_outbox_batch(
        db, "worker-recovery", limit=5, lease_seconds=30, now=t0 + timedelta(seconds=15)
    )
    assert [r.action_key for r in recovered] == ["dur-act-crash"]
    assert recovered[0].lease_owner == "worker-recovery"
    durable_engine.complete_outbox(db, "dur-act-crash", worker_id="worker-recovery")
    assert durable_engine.claim_outbox_batch(db, "worker-3", limit=5, lease_seconds=30, now=t0 + timedelta(seconds=20)) == []


def test_sse_last_event_id_replay_from_mission_events() -> None:
    with session_scope() as session:
        _cleanup(session)
        session.add(Project(id=PROJ_A, name="Durable A", root_path="/projects/dur-a", status="active"))
        session.add(Project(id=PROJ_B, name="Durable B", root_path="/projects/dur-b", status="active"))
        session.flush()
        session.add(Mission(id="dur-m1", project_id=PROJ_A, goal="Goal A", status="running"))
        session.add(Mission(id="dur-m2", project_id=PROJ_B, goal="Goal B", status="running"))
        session.flush()
        run_a = durable_engine.create_mission_run(session, "dur-m1", PROJ_A, run_id="dur-run-sse-a")
        run_b = durable_engine.create_mission_run(session, "dur-m2", PROJ_B, run_id="dur-run-sse-b")
        durable_engine.append_mission_event(session, run_a.id, "mission.one", {"n": 1}, "fp-1")
        durable_engine.append_mission_event(session, run_a.id, "mission.two", {"n": 2}, "fp-2")
        durable_engine.append_mission_event(session, run_a.id, "mission.three", {"n": 3}, "fp-3")
        durable_engine.append_mission_event(session, run_b.id, "mission.other", {"n": 9}, "fp-9")

    async def _collect(last_event_id: str | None, count: int) -> list[str]:
        fake_req = SimpleNamespace(
            state=SimpleNamespace(principal=Principal(user_id="usr-sse", role="admin", service=False))
        )
        resp = await stream_events(fake_req, project_id=[PROJ_A], last_event_id=last_event_id)
        frames: list[str] = []
        try:
            for _ in range(count):
                frame = await asyncio.wait_for(resp.body_iterator.__anext__(), timeout=2.0)
                frames.append(frame)
        finally:
            await resp.body_iterator.aclose()
        return frames

    try:
        # Numeric Last-Event-ID=1 replays seq 2 and 3 scoped to PROJ_A only.
        replayed = asyncio.run(_collect("1", 3))
        assert replayed[0] == ": connected\n\n"
        assert replayed[1].startswith("id: 2\nevent: mission.two\n")
        assert replayed[2].startswith("id: 3\nevent: mission.three\n")
        payload_two = json.loads(next(line[6:] for line in replayed[1].splitlines() if line.startswith("data: ")))
        assert payload_two["project_id"] == PROJ_A
        assert payload_two["payload"]["event"]["seq"] == 2

        # Numeric Last-Event-ID=0 replays from seq 1 onward.
        from_zero = asyncio.run(_collect("0", 4))
        assert [f.splitlines()[0] for f in from_zero[1:]] == ["id: 1", "id: 2", "id: 3"]

        # Non-numeric Last-Event-ID skips mission_events replay.
        async def _check_non_numeric() -> None:
            fake_req = SimpleNamespace(
                state=SimpleNamespace(principal=Principal(user_id="usr-sse", role="admin", service=False))
            )
            resp = await stream_events(fake_req, project_id=[PROJ_A], last_event_id="not-numeric")
            try:
                first = await asyncio.wait_for(resp.body_iterator.__anext__(), timeout=2.0)
                assert first == ": connected\n\n"
                with pytest.raises(asyncio.TimeoutError):
                    await asyncio.wait_for(resp.body_iterator.__anext__(), timeout=0.15)
            finally:
                await resp.body_iterator.aclose()

        asyncio.run(_check_non_numeric())
    finally:
        with session_scope() as session:
            _cleanup(session)

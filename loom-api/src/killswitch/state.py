"""Kill switch state. Postgres is authoritative; one Valkey hash mirrors it for the hot path.

The hash `loom:kill:state` maps a scope field (`platform`, `project:<id>`, `agent:<id>`) to its mode
(`pause` or `stop`). The hot-path check on claim, spawn and model call is one pipelined Valkey read.
The key `loom:coord:ready` marks a Valkey that has been rebuilt from Postgres. After a Valkey restart
the marker is gone, so dispatch refuses until `rebuild` has restored the kill state and live leases
(BR-LOCK-001.6). When Valkey cannot be reached the hot-path check reads Postgres instead, so a stop
is never ignored.
"""
import logging
from collections.abc import Mapping
from dataclasses import dataclass

import redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.db import session_scope
from lib.exceptions import KillSwitchActive, LoomError, ValidationFailed
from lib.leases import FENCE_PREFIX, LOCK_PREFIX, default_store
from lib.timeutil import aware, utcnow
from models.coordination import Claim, KillSwitchState
from models.run import Run

logger = logging.getLogger(__name__)

PLATFORM = "platform"
SCOPES = ("agent", "project", PLATFORM)
MODES = ("pause", "stop")
STATE_KEY = "loom:kill:state"
READY_KEY = "loom:coord:ready"
MAX_ID = 64
TASK_LEASE_PREFIX = "task:"
LIVE_RUNS = ("queued", "claimed", "running")


class CoordinationNotReady(LoomError):
    """Valkey is unreachable or still being rebuilt, so dispatch fails closed."""

    status_code = 503
    code = "coordination_not_ready"
    retryable = True


@dataclass(frozen=True)
class Block:
    """The switch that refuses an action."""

    scope: str
    scope_id: str
    mode: str

    def message(self, action: str) -> str:
        where = self.scope if self.scope == PLATFORM else f"{self.scope} {self.scope_id}"
        return f"{action} refused: kill switch {self.mode} is active at {where} scope"


def field_name(scope: str, scope_id: str) -> str:
    return PLATFORM if scope == PLATFORM else f"{scope}:{scope_id}"


def normalize(scope: str, scope_id: str | None) -> str:
    """Validate a scope and return its id (an empty string for the platform scope)."""
    if scope not in SCOPES:
        raise ValidationFailed(f"scope must be one of {', '.join(SCOPES)}", field="scope")
    if scope == PLATFORM:
        return ""
    ident = (scope_id or "").strip()
    if not ident or len(ident) > MAX_ID:
        raise ValidationFailed(f"scope_id is required for the {scope} scope", field="scope_id")
    return ident


def _text(value: bytes | str | None) -> str | None:
    return value.decode() if isinstance(value, bytes) else value


def _block(field: str, mode: str) -> Block:
    scope, _, ident = field.partition(":")
    return Block(scope, ident, mode)


@dataclass(frozen=True)
class Snapshot:
    """Every active switch, keyed by scope field."""

    entries: Mapping[str, str]

    def block_for(self, project_id: str | None = None, agent_id: str | None = None) -> Block | None:
        """The widest active switch covering the project and agent: platform, then project, then agent."""
        wanted = [PLATFORM]
        wanted += [f"project:{project_id}"] if project_id else []
        wanted += [f"agent:{agent_id}"] if agent_id else []
        for field in wanted:
            if field in self.entries:
                return _block(field, self.entries[field])
        return None

    def active(self, scope: str) -> list[tuple[str, str]]:
        """(scope id, mode) of every active switch at one scope."""
        prefix = f"{scope}:"
        return sorted((f[len(prefix):], m) for f, m in self.entries.items() if f.startswith(prefix))


def active_entries(db: Session) -> dict[str, str]:
    """Active switches from Postgres, the source of truth."""
    rows = db.scalars(select(KillSwitchState).where(KillSwitchState.active.is_(True)))
    return {field_name(row.scope, row.scope_id): row.mode for row in rows}


def _client() -> redis.Redis:
    return default_store().client


def mirror(scope: str, scope_id: str, active: bool, mode: str, client: redis.Redis | None = None) -> bool:
    """Write one switch to the Valkey mirror. False when Valkey is unreachable (Postgres still holds it)."""
    field = field_name(scope, scope_id)
    try:
        conn = client or _client()
        if active:
            conn.hset(STATE_KEY, field, mode)
        else:
            conn.hdel(STATE_KEY, field)
    except redis.RedisError:
        logger.warning("kill switch mirror write failed for %s; the reconcile job repairs it", field,
                       exc_info=True)
        return False
    return True


def _fence_floor_ms() -> int:
    return int(utcnow().timestamp() * 1000)


def rebuild(db: Session, client: redis.Redis | None = None) -> dict[str, int]:
    """Rewrite the kill state and every live lease from Postgres, then mark Valkey ready.

    Leases keep their holder token and remaining lifetime. Their fencing counter restarts at the
    current time in milliseconds so a restored holder never sees a smaller fence than before.
    """
    conn = client or _client()
    now = utcnow()
    entries = active_entries(db)
    live = db.scalars(select(Claim).where(Claim.expires_at > now).order_by(Claim.acquired_at.desc()))
    pipe = conn.pipeline(transaction=True)
    pipe.delete(STATE_KEY)
    if entries:
        pipe.hset(STATE_KEY, mapping=entries)
    restored = 0
    for row in live:
        ttl_ms = int((aware(row.expires_at) - now).total_seconds() * 1000)
        if ttl_ms <= 0:
            continue
        name = TASK_LEASE_PREFIX + row.task_id
        pipe.set(LOCK_PREFIX + name, row.lease_token, nx=True, px=ttl_ms)
        pipe.set(FENCE_PREFIX + name, _fence_floor_ms(), nx=True)
        restored += 1
    pipe.set(READY_KEY, "1")
    pipe.execute()
    logger.info("coordination state rebuilt: kill_entries=%d leases=%d", len(entries), restored)
    return {"kill_entries": len(entries), "leases": restored}


def reconcile(db: Session, client: redis.Redis | None = None) -> str:
    """Rebuild when Valkey lost its state, otherwise repair any drift between the mirror and Postgres."""
    conn = client or _client()
    if not conn.exists(READY_KEY):
        result = rebuild(db, conn)
        return f"rebuilt kill_entries={result['kill_entries']} leases={result['leases']}"
    mirrored = {_text(k): _text(v) for k, v in conn.hgetall(STATE_KEY).items()}
    wanted = active_entries(db)
    if mirrored == wanted:
        return "ok"
    pipe = conn.pipeline(transaction=True)
    pipe.delete(STATE_KEY)
    if wanted:
        pipe.hset(STATE_KEY, mapping=wanted)
    pipe.execute()
    return f"repaired mirror entries={len(wanted)}"


def load_snapshot(db: Session, client: redis.Redis | None = None) -> Snapshot:
    """Every active switch for dispatch. Fails closed when Valkey is unreachable or cannot be rebuilt."""
    try:
        conn = client or _client()
        if not conn.exists(READY_KEY):
            rebuild(db, conn)
        raw = conn.hgetall(STATE_KEY)
    except redis.RedisError as err:
        raise CoordinationNotReady("coordination store is not ready; dispatch is refused") from err
    return Snapshot({_text(k): _text(v) for k, v in raw.items()})


def _read(conn: redis.Redis, project_id: str | None, agent_id: str | None) -> tuple[bool, Snapshot]:
    fields = [PLATFORM]
    fields += [f"project:{project_id}"] if project_id else []
    fields += [f"agent:{agent_id}"] if agent_id else []
    pipe = conn.pipeline(transaction=False)
    pipe.exists(READY_KEY)
    pipe.hmget(STATE_KEY, fields)
    ready, values = pipe.execute()
    found = {f: _text(v) for f, v in zip(fields, values) if v is not None}
    return bool(ready), Snapshot(found)


def check(project_id: str | None = None, agent_id: str | None = None,
          client: redis.Redis | None = None) -> Block | None:
    """Hot-path check: the switch that covers this project and agent, or None.

    One pipelined Valkey read. A Valkey that lost its state is rebuilt from Postgres first, and an
    unreachable Valkey falls back to Postgres.
    """
    try:
        conn = client or _client()
        ready, snap = _read(conn, project_id, agent_id)
        if not ready:
            with session_scope() as db:
                rebuild(db, conn)
            _, snap = _read(conn, project_id, agent_id)
        return snap.block_for(project_id, agent_id)
    except redis.RedisError:
        logger.warning("kill switch check fell back to Postgres; Valkey unreachable", exc_info=True)
        with session_scope() as db:
            return Snapshot(active_entries(db)).block_for(project_id, agent_id)


def require_open(project_id: str | None = None, agent_id: str | None = None, action: str = "work",
                 client: redis.Redis | None = None) -> None:
    """Raise KillSwitchActive (HTTP 423) while a switch covers the project or agent."""
    block = check(project_id, agent_id, client)
    if block is not None:
        raise KillSwitchActive(block.message(action))


def runs_to_stop(db: Session, run_ids: list[str]) -> list[str]:
    """Runs a runner must stop now: no longer active, or covered by a stop switch."""
    if not run_ids:
        return []
    snap = Snapshot(active_entries(db))
    live = {r.id: r for r in db.scalars(select(Run).where(Run.id.in_(run_ids), Run.status.in_(LIVE_RUNS)))}
    stop = []
    for run_id in run_ids:
        run = live.get(run_id)
        block = snap.block_for(run.project_id, run.agent_id) if run else None
        if run is None or (block is not None and block.mode == "stop"):
            stop.append(run_id)
    return stop


def list_states(db: Session) -> list[dict]:
    """Active switches for the API and the status payload."""
    rows = db.scalars(select(KillSwitchState).where(KillSwitchState.active.is_(True))
                      .order_by(KillSwitchState.scope, KillSwitchState.scope_id))
    return [{"scope": r.scope, "scope_id": r.scope_id, "mode": r.mode, "activated_by": r.activated_by,
             "activated_at": aware(r.activated_at).isoformat() if r.activated_at else None} for r in rows]

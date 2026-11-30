"""Scheduler leader election and heartbeat over the Valkey lease (BR-LOCK-001, D-12).

Any number of loom-api-scheduler replicas may run. Each one tries to take the owner-checked lock
`scheduler:leader`; only the holder claims jobs. The holder renews the lock from the event loop, so
a long model call running in a worker thread never lets the lease lapse, and a crashed leader is
replaced within one TTL. The leader token is also the owner stamped on planner in-flight markers,
so a marker written by a dead leader is recognised as abandoned by its successor.

The leader publishes a heartbeat key in Valkey on every tick. The API reads it for staleness, so
the API process needs no scheduler loop of its own.
"""
import json
import logging
import time

import redis

from lib.leases import Lease, LeaseStore, default_store
from lib.timeutil import new_id

logger = logging.getLogger(__name__)
LOCK_NAME = "scheduler:leader"
HEARTBEAT_KEY = "loom:scheduler:heartbeat"
# One lease interval. Renewed every tick, so a dead leader is replaced within this time.
LEASE_TTL_MS = 30_000
HEARTBEAT_TTL_SECONDS = 300
# Used as planner owner only when code runs outside an elected loop (direct calls, tests).
_FALLBACK_OWNER = new_id("proc")
_lease: Lease | None = None


def owner_id() -> str:
    """The token that identifies this scheduler as owner of in-flight work."""
    return _lease.token if _lease is not None else _FALLBACK_OWNER


def is_leader() -> bool:
    return _lease is not None


def campaign(store: LeaseStore | None = None) -> bool:
    """Renew the held lease or try to take it. Fails closed: an unreachable Valkey means not leader."""
    global _lease
    store = store or default_store()
    try:
        if _lease is not None and store.renew(_lease):
            return True
        if _lease is not None:
            logger.warning("scheduler leadership lost")
        _lease = store.acquire(LOCK_NAME, LEASE_TTL_MS)
    except redis.RedisError:
        logger.warning("scheduler leader election unavailable; Valkey unreachable", exc_info=True)
        _lease = None
        return False
    if _lease is not None:
        logger.info("scheduler became leader fence=%d", _lease.fence)
    return _lease is not None


def resign(store: LeaseStore | None = None) -> None:
    """Release leadership on clean shutdown so a standby takes over without waiting for the TTL."""
    global _lease
    lease, _lease = _lease, None
    if lease is None:
        return
    try:
        (store or default_store()).release(lease)
    except redis.RedisError:
        logger.warning("could not release scheduler lease", exc_info=True)


def publish_heartbeat(store: LeaseStore | None = None, now: float | None = None) -> None:
    """Record that the leader is ticking. Only the leader calls this."""
    if _lease is None:
        return
    body = json.dumps({"holder": _lease.token, "fence": _lease.fence, "ts": now if now is not None else time.time()})
    (store or default_store()).client.set(HEARTBEAT_KEY, body, ex=HEARTBEAT_TTL_SECONDS)


def heartbeat_age(store: LeaseStore | None = None, now: float | None = None) -> float | None:
    """Seconds since the leader last ticked, or None when no heartbeat exists or Valkey is unreachable."""
    try:
        raw = (store or default_store()).client.get(HEARTBEAT_KEY)
    except redis.RedisError:
        return None
    if not raw:
        return None
    try:
        stamp = float(json.loads(raw)["ts"])
    except (ValueError, KeyError, TypeError):
        return None
    return round(max(0.0, (now if now is not None else time.time()) - stamp), 1)

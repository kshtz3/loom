"""Valkey sliding-window usage counters per credential, mirrored to `credential_usage` in Postgres.

Each call adds one member `<call id>:<tokens>:<microcents>` to the sorted set `loom:usage:<credential>`
scored by time in milliseconds. Members older than the window are trimmed on every write and read.
The counters are a fast view for rate decisions; Postgres stays the durable record, so a Valkey
failure is logged and never fails a call.
"""
import logging
import time

import redis

from lib.leases import default_store

logger = logging.getLogger(__name__)

KEY_PREFIX = "loom:usage:"
WINDOW_SECONDS = 60


def _key(credential_id: str) -> str:
    return KEY_PREFIX + credential_id


def add(credential_id: str, call_id: str, tokens: int, microcents: int | None, now_ms: int | None = None,
        window_seconds: int = WINDOW_SECONDS) -> bool:
    """Count one call in the credential window. False when Valkey is unreachable."""
    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    try:
        pipe = default_store().client.pipeline(transaction=True)
        pipe.zremrangebyscore(_key(credential_id), "-inf", moment - window_seconds * 1000)
        pipe.zadd(_key(credential_id), {f"{call_id}:{tokens}:{microcents or 0}": moment})
        pipe.expire(_key(credential_id), window_seconds)
        pipe.execute()
    except redis.RedisError:
        logger.warning("usage window write failed for %s", credential_id, exc_info=True)
        return False
    return True


def totals(credential_id: str, now_ms: int | None = None, window_seconds: int = WINDOW_SECONDS) -> dict | None:
    """Requests, tokens and microcents in the sliding window, or None when Valkey is unreachable."""
    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    try:
        client = default_store().client
        client.zremrangebyscore(_key(credential_id), "-inf", moment - window_seconds * 1000)
        members = client.zrange(_key(credential_id), 0, -1)
    except redis.RedisError:
        logger.warning("usage window read failed for %s", credential_id, exc_info=True)
        return None
    tokens = microcents = 0
    for raw in members:
        _, token_text, micro_text = (raw.decode() if isinstance(raw, bytes) else raw).rsplit(":", 2)
        tokens += int(token_text)
        microcents += int(micro_text)
    return {"requests": len(members), "tokens": tokens, "microcents": microcents}

"""Small keyed marks shared by the API and the scheduler.

The manager marks a container before it stops or restarts it on purpose, so the exit watcher can tell
an intentional stop from a crash. The watcher also records each exit it has handled and which warm
containers are busy. Marks live in Valkey so both processes see them, and expire on their own.
"""
import threading
import time
from typing import Protocol

import redis

PREFIX = "loom:container:"
INTENT_TTL = 300
SEEN_TTL = 7 * 24 * 3600
BUSY_TTL = 24 * 3600


class Ledger(Protocol):
    def set_nx(self, key: str, ttl: int) -> bool: ...
    def exists(self, key: str) -> bool: ...
    def set(self, key: str, ttl: int) -> None: ...
    def delete(self, key: str) -> None: ...
    def put(self, key: str, value: str, ttl: int) -> None: ...
    def get(self, key: str) -> str | None: ...


class ValkeyLedger:
    """Marks stored in Valkey."""

    def __init__(self, client: redis.Redis) -> None:
        self._client = client

    def set_nx(self, key: str, ttl: int) -> bool:
        return bool(self._client.set(PREFIX + key, "1", nx=True, ex=ttl))

    def exists(self, key: str) -> bool:
        return bool(self._client.exists(PREFIX + key))

    def set(self, key: str, ttl: int) -> None:
        self._client.set(PREFIX + key, "1", ex=ttl)

    def delete(self, key: str) -> None:
        self._client.delete(PREFIX + key)

    def put(self, key: str, value: str, ttl: int) -> None:
        self._client.set(PREFIX + key, value, ex=ttl)

    def get(self, key: str) -> str | None:
        raw = self._client.get(PREFIX + key)
        return None if raw is None else (raw.decode() if isinstance(raw, bytes) else str(raw))


class MemoryLedger:
    """In-process marks with the same behavior, for a single process and for tests."""

    def __init__(self) -> None:
        self._items: dict[str, float] = {}
        self._values: dict[str, str] = {}
        self._lock = threading.Lock()

    def _live(self, key: str) -> bool:
        expiry = self._items.get(key)
        if expiry is not None and expiry <= time.monotonic():
            del self._items[key]
            return False
        return expiry is not None

    def set_nx(self, key: str, ttl: int) -> bool:
        with self._lock:
            if self._live(key):
                return False
            self._items[key] = time.monotonic() + ttl
            return True

    def exists(self, key: str) -> bool:
        with self._lock:
            return self._live(key)

    def set(self, key: str, ttl: int) -> None:
        with self._lock:
            self._items[key] = time.monotonic() + ttl

    def delete(self, key: str) -> None:
        with self._lock:
            self._items.pop(key, None)
            self._values.pop(key, None)

    def put(self, key: str, value: str, ttl: int) -> None:
        with self._lock:
            self._items[key] = time.monotonic() + ttl
            self._values[key] = value

    def get(self, key: str) -> str | None:
        with self._lock:
            return self._values.get(key) if self._live(key) else None


def default_ledger() -> Ledger:
    """Ledger bound to the configured Valkey, sharing the lease store's connection."""
    from lib.leases import default_store
    return ValkeyLedger(default_store().client)


def intent_key(container_id: str) -> str:
    return f"intent:{container_id}"


def seen_key(container_id: str, finished_at: str) -> str:
    return f"seen:{container_id}:{finished_at}"


def busy_key(container_id: str) -> str:
    return f"busy:{container_id}"


def peak_key(container_id: str) -> str:
    return f"peak:{container_id}"

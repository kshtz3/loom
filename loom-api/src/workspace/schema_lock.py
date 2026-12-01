"""Single-writer lock for the database schema (task 8.34).

Only the holder of the `db-migration-owner` lease may change `models/**` or `migrations/**`. Other
attempts keep working on everything else. The lease lives in Valkey with a TTL, so a crashed owner
frees the schema without anyone clearing it by hand, and the fencing token grows on each acquire.
"""
from pathlib import PurePosixPath

from lib.exceptions import ConflictError
from lib.leases import Lease, LeaseStore

LOCK_NAME = "db-migration-owner"
DEFAULT_TTL_MS = 30 * 60 * 1000
SCHEMA_DIRECTORIES = frozenset({"models", "migrations"})


def touches_schema(path: str) -> bool:
    """True when the repository path is inside a `models` or `migrations` directory."""
    parts = PurePosixPath((path or "").replace("\\", "/")).parts
    return any(part in SCHEMA_DIRECTORIES for part in parts[:-1])


def schema_paths(paths: list[str]) -> list[str]:
    """The subset of `paths` that falls under the schema lock."""
    return [p for p in paths if touches_schema(p)]


class SchemaLock:
    """The exclusive `db-migration-owner` lease."""

    def __init__(self, store: LeaseStore, ttl_ms: int = DEFAULT_TTL_MS) -> None:
        self._store = store
        self._ttl_ms = ttl_ms

    def holder(self) -> str | None:
        """The token of the current owner, or None when the schema is free."""
        return self._store.holder(LOCK_NAME)

    def acquire(self, owner: str) -> Lease | None:
        """Take ownership. The current owner gets its lease renewed. None while someone else owns it."""
        if self._store.holder(LOCK_NAME) == owner:
            lease = Lease(LOCK_NAME, owner, 0, self._ttl_ms)
            return lease if self._store.renew(lease) else self._store.acquire(LOCK_NAME, self._ttl_ms, owner)
        return self._store.acquire(LOCK_NAME, self._ttl_ms, owner)

    def release(self, owner: str) -> bool:
        """Give up ownership. False when `owner` does not hold the lock."""
        return self._store.release(Lease(LOCK_NAME, owner, 0, self._ttl_ms))

    def require(self, owner: str, paths: list[str]) -> Lease | None:
        """Allow a change set. Schema paths need ownership, which this call takes when it is free.

        Returns the lease when schema paths are involved and None when they are not. Raises
        ConflictError while another attempt owns the schema.
        """
        if not schema_paths(paths):
            return None
        lease = self.acquire(owner)
        if lease is None:
            raise ConflictError("another attempt owns the database schema (db-migration-owner)", field="paths",
                                retryable=True)
        return lease

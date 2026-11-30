"""Valkey leases, owner-checked locks and sliding-window counters (BR-LOCK-001).

Every check-and-change runs as one Lua script, so a holder can renew or release only while the
stored token still equals the token it supplies. Each successful acquire returns a fencing
token that grows without bound for a given lock name, so downstream writers can reject work
from a holder that lost its lease.
"""
import secrets
import uuid
from dataclasses import dataclass

import redis

LOCK_PREFIX = "loom:lock:"
FENCE_PREFIX = "loom:fence:"
WINDOW_PREFIX = "loom:rate:"

# KEYS[1]=lock, KEYS[2]=fence counter; ARGV[1]=token, ARGV[2]=ttl ms. Returns fence or 0.
ACQUIRE_LUA = """
if redis.call('SET', KEYS[1], ARGV[1], 'NX', 'PX', ARGV[2]) then
  return redis.call('INCR', KEYS[2])
end
return 0
"""

# KEYS[1]=lock; ARGV[1]=token, ARGV[2]=ttl ms. Returns 1 when renewed, else 0.
RENEW_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('PEXPIRE', KEYS[1], ARGV[2])
end
return 0
"""

# KEYS[1]=lock; ARGV[1]=token. Returns 1 when released, else 0.
RELEASE_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
"""

# KEYS[1]=window set; ARGV[1]=window ms, ARGV[2]=limit, ARGV[3]=unique member.
# Returns {allowed, count after the call}. Time comes from the server so clients need no sync.
WINDOW_LUA = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - tonumber(ARGV[1]))
local count = redis.call('ZCARD', KEYS[1])
if count < tonumber(ARGV[2]) then
  redis.call('ZADD', KEYS[1], now, ARGV[3])
  redis.call('PEXPIRE', KEYS[1], ARGV[1])
  return {1, count + 1}
end
return {0, count}
"""


def default_store() -> "LeaseStore":
    """The process-wide LeaseStore bound to the configured Valkey (connects on first use)."""
    global _DEFAULT
    if _DEFAULT is None:
        from config import settings

        _DEFAULT = LeaseStore(redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=2,
                                                   socket_timeout=2))
    return _DEFAULT


_DEFAULT: "LeaseStore | None" = None


def decide_cas(current_token: str | None, supplied_token: str | None) -> bool:
    """Compare-and-swap decision: true only when a holder exists and the tokens are identical."""
    if not current_token or not supplied_token:
        return False
    return secrets.compare_digest(current_token.encode(), supplied_token.encode())


def new_token() -> str:
    """Return a unique, unguessable holder token."""
    return uuid.uuid4().hex


@dataclass(frozen=True)
class Lease:
    """A held lock: the name, the holder token and the fencing token of this acquisition."""

    name: str
    token: str
    fence: int
    ttl_ms: int


class LeaseStore:
    """Lease and lock operations against one Valkey."""

    def __init__(self, client: redis.Redis) -> None:
        self._client = client
        self._acquire = client.register_script(ACQUIRE_LUA)
        self._renew = client.register_script(RENEW_LUA)
        self._release = client.register_script(RELEASE_LUA)
        self._window = client.register_script(WINDOW_LUA)

    @property
    def client(self) -> redis.Redis:
        """The underlying Valkey client, shared with modules that mirror their own state."""
        return self._client

    def acquire(self, name: str, ttl_ms: int, token: str | None = None) -> Lease | None:
        """Take the lock if free. Returns None while another holder has it."""
        holder = token or new_token()
        fence = int(self._acquire(keys=[LOCK_PREFIX + name, FENCE_PREFIX + name],
                                  args=[holder, ttl_ms]))
        return Lease(name, holder, fence, ttl_ms) if fence else None

    def renew(self, lease: Lease) -> bool:
        """Extend the lease for another full TTL. False when the token no longer holds it."""
        return bool(self._renew(keys=[LOCK_PREFIX + lease.name], args=[lease.token, lease.ttl_ms]))

    def heartbeat(self, lease: Lease) -> bool:
        """Heartbeat helper: renew the lease; False means ownership was lost."""
        return self.renew(lease)

    def release(self, lease: Lease) -> bool:
        """Delete the lock only when the token matches."""
        return bool(self._release(keys=[LOCK_PREFIX + lease.name], args=[lease.token]))

    def holder(self, name: str) -> str | None:
        """Return the current holder token, or None when the lock is free or expired."""
        value = self._client.get(LOCK_PREFIX + name)
        return value.decode() if isinstance(value, bytes) else value

    def ttl_ms(self, name: str) -> int:
        """Remaining lifetime in milliseconds; negative when the lock does not exist."""
        return int(self._client.pttl(LOCK_PREFIX + name))

    def hit(self, credential_id: str, window_ms: int, limit: int) -> tuple[bool, int]:
        """Count one request in the credential's sliding window.

        Returns (allowed, requests in the window). A denied request is not counted.
        """
        allowed, count = self._window(keys=[WINDOW_PREFIX + credential_id],
                                      args=[window_ms, limit, uuid.uuid4().hex])
        return bool(allowed), int(count)

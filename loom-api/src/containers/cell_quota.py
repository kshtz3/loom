"""Per-cell quota ledger (RPM, TPM, cost) in Valkey and per-cell Project/Role ACLs.

A cell is one credential key or pool inside one project. Its counters never mix with another cell's,
and an ACL miss is a denial: there is no fallback to another project's cell.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import redis

from lib.exceptions import ValidationFailed

logger = logging.getLogger(__name__)

KEY_PREFIX = "loom:cell:"
MINUTE = 60
DAY = 86400

# KEYS[1]=rpm, KEYS[2]=tpm, KEYS[3]=cost; ARGV: tokens, cost_micro, rpm_cap, tpm_cap, cost_cap (0 = no cap).
# All counters change together or not at all. Returns {1} when admitted or {0, name of the exceeded cap}.
RESERVE_LUA = """
local function over(key, add, cap)
  return tonumber(cap) > 0 and (tonumber(redis.call('GET', key) or '0') + add) > tonumber(cap)
end
if over(KEYS[1], 1, ARGV[3]) then return {0, 'rpm'} end
if over(KEYS[2], tonumber(ARGV[1]), ARGV[4]) then return {0, 'tpm'} end
if over(KEYS[3], tonumber(ARGV[2]), ARGV[5]) then return {0, 'cost'} end
redis.call('INCRBY', KEYS[1], 1)
redis.call('EXPIRE', KEYS[1], 120)
redis.call('INCRBY', KEYS[2], ARGV[1])
redis.call('EXPIRE', KEYS[2], 120)
redis.call('INCRBY', KEYS[3], ARGV[2])
redis.call('EXPIRE', KEYS[3], 172800)
return {1}
"""


@dataclass(frozen=True)
class CellLimits:
    """Caps for one cell. Zero means no cap for that dimension."""

    rpm: int = 0
    tpm: int = 0
    daily_cost_micro: int = 0


@dataclass(frozen=True)
class CellAcl:
    """Who may use a cell: its owning project and the roles allowed to run work in it."""

    project_id: str
    roles: frozenset[str] = field(default_factory=frozenset)

    def authorize(self, project_id: str, role: str) -> None:
        """Raise unless the project owns the cell and the role is listed. Empty role list denies all."""
        if project_id != self.project_id or role not in self.roles:
            raise ValidationFailed("credential cell is not available to this project or role", field="credential_key_id")


def cell_key(cell: str, dimension: str, bucket: int) -> str:
    if not cell or ":" in cell:
        raise ValidationFailed("cell id must be non-empty and contain no colon", field="credential_key_id")
    return f"{KEY_PREFIX}{cell}:{dimension}:{bucket}"


class CellLedger:
    """Atomic quota admission and usage for execution cells."""

    def __init__(self, client, clock=time.time) -> None:
        self._client = client
        self._clock = clock
        self._reserve = client.register_script(RESERVE_LUA)

    def reserve(self, cell: str, limits: CellLimits, tokens: int = 0, cost_micro: int = 0) -> tuple[bool, str | None]:
        """Admit one request, or return (False, exceeded dimension). Nothing is counted on denial."""
        if tokens < 0 or cost_micro < 0:
            raise ValidationFailed("tokens and cost must not be negative", field="usage")
        now = int(self._clock())
        keys = [cell_key(cell, "rpm", now // MINUTE), cell_key(cell, "tpm", now // MINUTE),
                cell_key(cell, "cost", now // DAY)]
        result = self._reserve(keys=keys, args=[tokens, cost_micro, limits.rpm, limits.tpm, limits.daily_cost_micro])
        if int(result[0]) == 1:
            return True, None
        exceeded = result[1]
        return False, exceeded.decode() if isinstance(exceeded, bytes) else str(exceeded)

    def usage(self, cell: str) -> dict[str, int]:
        """Current-window counters for a cell."""
        now = int(self._clock())
        buckets = {"rpm": now // MINUTE, "tpm": now // MINUTE, "cost": now // DAY}
        return {name: int(self._client.get(cell_key(cell, name, bucket)) or 0) for name, bucket in buckets.items()}


def sanitize_cell_id(project_id: str, credential_key_id: str | None) -> str:
    """Return a colon-free execution cell identifier scoped to one project and credential/pool."""
    clean_proj = (project_id or "default").strip().replace(":", "_") or "default"
    clean_key = (credential_key_id or "default").strip().replace(":", "_") or "default"
    return f"{clean_proj}_{clean_key}"


def limits_from_credential(cred: Mapping[str, Any] | None) -> CellLimits:
    """Build Valkey CellLimits from credential metadata or Credential model attributes."""
    if not isinstance(cred, Mapping):
        return CellLimits()
    rpm = int(cred.get("rpm_limit") or cred.get("rpm") or cred.get("request_limit") or 0)
    tpm = int(cred.get("tpm_limit") or cred.get("tpm") or cred.get("token_limit") or 0)
    cost_micro = int(cred.get("daily_cost_micro") or 0)
    if cost_micro == 0 and cred.get("budget_cents") is not None:
        cost_micro = int(cred["budget_cents"]) * 10_000
    return CellLimits(rpm=max(0, rpm), tpm=max(0, tpm), daily_cost_micro=max(0, cost_micro))


def _has_active_limits(limits: CellLimits) -> bool:
    return limits.rpm > 0 or limits.tpm > 0 or limits.daily_cost_micro > 0


def reserve_for_cell(
    project_id: str,
    credential_key_id: str | None,
    limits: CellLimits,
    *,
    ledger: CellLedger | None = None,
    tokens: int = 0,
    cost_micro: int = 0,
) -> tuple[bool, str | None]:
    """Reserve one admission unit in the execution cell ledger; fails closed when capped and unreachable."""
    cell = sanitize_cell_id(project_id, credential_key_id)
    try:
        active = ledger
        if active is None:
            from lib.leases import default_store

            active = CellLedger(default_store().client)
        return active.reserve(cell, limits, tokens=tokens, cost_micro=cost_micro)
    except redis.RedisError:
        if _has_active_limits(limits):
            logger.warning("cell quota store unreachable while enforcing limits for %s", cell, exc_info=True)
            return False, "quota_store_unavailable"
        logger.debug("cell quota counter skipped without active caps for %s", cell, exc_info=True)
        return True, None

"""Pure credential headroom and selection logic. No database, clock or network access.

Headroom of a dimension is `limit - used`. A dimension without a limit is untracked and never
blocks selection. A credential is eligible only when every tracked dimension is strictly positive.
"""
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime

DIMENSIONS = ("requests", "tokens", "cost_cents")


@dataclass(frozen=True)
class Candidate:
    """A pool member as seen by the selector. `None` limits are untracked."""

    id: str
    provider: str
    request_limit: int | None = None
    token_limit: int | None = None
    budget_cents: int | None = None
    used_requests: int = 0
    used_tokens: int = 0
    used_cost_cents: int = 0
    last_used_at: datetime | None = None


@dataclass(frozen=True)
class Requirements:
    """What the caller needs from a credential."""

    provider: str | None = None
    min_requests: int = 1
    min_tokens: int = 1
    min_cost_cents: int = 1


def headroom(candidate: Candidate) -> dict[str, int | None]:
    """Remaining capacity per dimension; `None` marks an untracked dimension."""
    pairs = (
        ("requests", candidate.request_limit, candidate.used_requests),
        ("tokens", candidate.token_limit, candidate.used_tokens),
        ("cost_cents", candidate.budget_cents, candidate.used_cost_cents),
    )
    return {name: None if limit is None else limit - used for name, limit, used in pairs}


def has_headroom(candidate: Candidate, requirements: Requirements | None = None) -> bool:
    """True when every tracked dimension is strictly positive and covers the stated minimum."""
    need = requirements or Requirements()
    minimum = {"requests": need.min_requests, "tokens": need.min_tokens, "cost_cents": need.min_cost_cents}
    for name, remaining in headroom(candidate).items():
        if remaining is not None and (remaining <= 0 or remaining < minimum[name]):
            return False
    return True


def _remaining_ratio(candidate: Candidate) -> float:
    limits = {"requests": candidate.request_limit, "tokens": candidate.token_limit,
              "cost_cents": candidate.budget_cents}
    ratios = [remaining / limits[name] for name, remaining in headroom(candidate).items()
              if remaining is not None and limits[name]]
    return min(ratios) if ratios else 1.0


def _order_key(candidate: Candidate) -> tuple[float, float, str]:
    """Most remaining capacity first, then least recently used (never used first), then id."""
    used_at = candidate.last_used_at.timestamp() if candidate.last_used_at else float("-inf")
    return (-_remaining_ratio(candidate), used_at, candidate.id)


def select_credential(pool: Iterable[Candidate], requirements: Requirements | None = None,
                      exclude: Collection[str] = ()) -> Candidate | None:
    """Pick the best eligible member of `pool`, or None so the caller can queue the task.

    Only members of `pool` are ever returned, so a credential outside the pool is never used.
    `exclude` removes credentials that already failed (failover).
    """
    need = requirements or Requirements()
    eligible = [c for c in pool
                if c.id not in exclude
                and (need.provider is None or c.provider == need.provider)
                and has_headroom(c, need)]
    return min(eligible, key=_order_key) if eligible else None

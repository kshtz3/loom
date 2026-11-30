"""Property 8: Credential selection never returns an ineligible credential (task 4.10).

`select_credential(pool, requirements, exclude)` only returns a pool member whose every
tracked dimension has strictly positive headroom covering the stated minimum, never a
credential outside the pool, and never an excluded one. Pure function: no database.
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from credentials.selection import (  # noqa: E402
    Candidate,
    Requirements,
    has_headroom,
    headroom,
    select_credential,
)

FIXED = datetime(2026, 1, 1, tzinfo=None)


def _candidate(cid: str, provider: str = "p", **limits_used) -> Candidate:
    defaults = dict(
        id=cid,
        provider=provider,
        request_limit=10,
        token_limit=100,
        budget_cents=1000,
        used_requests=0,
        used_tokens=0,
        used_cost_cents=0,
        last_used_at=FIXED,
    )
    defaults.update(limits_used)
    return Candidate(**defaults)


def test_select_returns_none_when_pool_is_empty() -> None:
    assert select_credential([]) is None


def test_select_returns_none_when_nothing_has_headroom() -> None:
    pool = [
        _candidate("a", used_requests=10),
        _candidate("b", used_tokens=100),
        _candidate("c", used_cost_cents=1000),
    ]
    assert select_credential(pool) is None


def test_select_never_returns_excluded_credential() -> None:
    pool = [_candidate("a", used_requests=0), _candidate("b", used_requests=0)]
    chosen = select_credential(pool, exclude={"a"})
    assert chosen is not None and chosen.id == "b"


def test_select_never_returns_out_of_pool_credential() -> None:
    pool = [_candidate("a"), _candidate("b")]
    chosen = select_credential(pool)
    assert chosen is not None and chosen.id in {"a", "b"}


def test_select_respects_provider_requirement() -> None:
    pool = [_candidate("a", provider="openai"), _candidate("b", provider="nvidia")]
    chosen = select_credential(pool, requirements=Requirements(provider="nvidia"))
    assert chosen is not None and chosen.provider == "nvidia"


def test_selected_credential_has_positive_headroom_on_every_dimension() -> None:
    pool = [_candidate("a"), _candidate("b", token_limit=5, used_tokens=5)]
    chosen = select_credential(pool)
    assert chosen is not None and chosen.id == "a"
    for name, remaining in headroom(chosen).items():
        if remaining is not None:
            assert remaining > 0, f"{chosen.id} has non-positive {name}"


def test_untracked_dimensions_never_block_selection() -> None:
    pool = [_candidate("a", request_limit=None, token_limit=None, budget_cents=None)]
    assert select_credential(pool) is not None


def test_select_picks_most_remaining_capacity_first() -> None:
    pool = [
        _candidate("a", used_requests=9),  # 1 left of 10 -> ratio 0.1
        _candidate("b", used_requests=1),  # 9 left of 10 -> ratio 0.9
    ]
    assert select_credential(pool).id == "b"

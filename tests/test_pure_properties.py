"""Hypothesis properties over the pure decision functions (tasks 4.10, 5.5, 5.7, 5.9, 6.9, 7.2, 8.9).

Every test runs at least 100 generated examples. The functions under test take only in-memory
arguments, except the live Valkey check in 5.5, which uses its own database number.
"""
from __future__ import annotations

import sys
import uuid
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import redis
from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from config import settings as loom_settings  # noqa: E402
from credentials.selection import Candidate, Requirements, select_credential  # noqa: E402
from lib.exceptions import ValidationFailed  # noqa: E402
from lib.leases import LeaseStore, decide_cas  # noqa: E402
from metering import cost  # noqa: E402
from services.claims import CONFLICTS, decide_claim  # noqa: E402
from services.scope_graph import TaskScope, build  # noqa: E402
from swarm.limits import HARD_MAX_DEPTH, _evaluate_limits  # noqa: E402
from workspace.paths import is_valid_path, validate_path  # noqa: E402

EXAMPLES = settings(max_examples=150, deadline=None)
LIVE_VALKEY_DB = 14


# ---- Property 8 (task 4.10) ----------------------------------------------------------------

_LIMIT = st.one_of(st.none(), st.integers(min_value=0, max_value=20))


@st.composite
def _candidates(draw: st.DrawFn) -> list[Candidate]:
    count = draw(st.integers(min_value=0, max_value=8))
    return [
        Candidate(id=f"c{i}", provider=draw(st.sampled_from(["openai", "nvidia"])),
                  request_limit=draw(_LIMIT), token_limit=draw(_LIMIT), budget_cents=draw(_LIMIT),
                  used_requests=draw(st.integers(0, 25)), used_tokens=draw(st.integers(0, 25)),
                  used_cost_cents=draw(st.integers(0, 25)), last_used_at=datetime(2026, 1, 1))
        for i in range(count)
    ]


def _eligible(item: Candidate, provider: str | None) -> bool:
    """Independent statement of eligibility: strictly positive headroom on every tracked dimension."""
    pairs = ((item.request_limit, item.used_requests), (item.token_limit, item.used_tokens),
             (item.budget_cents, item.used_cost_cents))
    return all(limit is None or used < limit for limit, used in pairs) and provider in (None, item.provider)


# Feature: loom-platform, Property 8: Credential selection never returns an ineligible credential
@EXAMPLES
@given(pool=_candidates(), excluded=st.sets(st.sampled_from([f"c{i}" for i in range(8)])),
       provider=st.sampled_from([None, "openai", "nvidia"]))
def test_property_8_selection_never_returns_an_ineligible_credential(
    pool: list[Candidate], excluded: set[str], provider: str | None,
) -> None:
    """Feature: loom-platform, Property 8: Credential selection never returns an ineligible credential."""
    chosen = select_credential(pool, Requirements(provider=provider), exclude=excluded)
    eligible = [c for c in pool if c.id not in excluded and _eligible(c, provider)]
    if chosen is None:
        assert eligible == []
        return
    assert chosen in pool and chosen.id not in excluded and _eligible(chosen, provider)


# ---- Property 5 (task 5.5) -----------------------------------------------------------------

_TOKEN = st.one_of(st.none(), st.just(""), st.text(alphabet="abc123", min_size=1, max_size=6))


# Feature: loom-platform, Property 5: Lock compare-and-swap only succeeds for the matching holder token
@EXAMPLES
@given(current=_TOKEN, supplied=_TOKEN)
def test_property_5_cas_succeeds_only_for_the_matching_holder(current: str | None, supplied: str | None) -> None:
    """Feature: loom-platform, Property 5: Lock compare-and-swap only succeeds for the matching holder token."""
    assert decide_cas(current, supplied) is (bool(current) and current == supplied)


def _valkey() -> redis.Redis:
    url = urlunsplit(urlsplit(loom_settings.valkey_url)._replace(path=f"/{LIVE_VALKEY_DB}"))
    return redis.Redis.from_url(url, socket_connect_timeout=2)


# Feature: loom-platform, Property 5: Lock compare-and-swap only succeeds for the matching holder token
@EXAMPLES
@given(use_holder=st.booleans(), stranger=st.text(alphabet="abc123", min_size=1, max_size=6))
def test_property_5_live_valkey_release_matches_the_token_rule(use_holder: bool, stranger: str) -> None:
    """Feature: loom-platform, Property 5: Lock compare-and-swap only succeeds for the matching holder token."""
    store = LeaseStore(_valkey())
    name = "prop5-" + uuid.uuid4().hex
    lease = store.acquire(name, 5000)
    assert lease is not None
    supplied = type(lease)(name, lease.token if use_holder else stranger + "-x", lease.fence, lease.ttl_ms)
    released = store.release(supplied)
    assert released is decide_cas(lease.token, supplied.token)
    assert (store.holder(name) is None) is released
    store.release(lease)


# ---- Property 3 (task 5.7) -----------------------------------------------------------------

# Feature: loom-platform, Property 3: Exactly one claim is granted under concurrent requests
@EXAMPLES
@given(requesters=st.lists(st.sampled_from(["a1", "a2", "a3", "a4"]), min_size=1, max_size=12))
def test_property_3_exactly_one_claim_is_granted(requesters: list[str]) -> None:
    """Feature: loom-platform, Property 3: Exactly one claim is granted under concurrent requests."""
    status, assigned, held = "ready", None, False
    grants, conflicts = [], []
    for agent in requesters:
        reason = decide_claim(status, assigned, agent, held)
        if reason is None:
            grants.append(agent)
            status, assigned, held = "claimed", agent, True
        else:
            conflicts.append(reason)
    assert len(grants) == 1 and grants[0] == requesters[0]
    assert len(conflicts) == len(requesters) - 1
    assert all(reason in CONFLICTS for reason in conflicts)


# ---- Property 4 (task 5.9) -----------------------------------------------------------------

_PATHS = ["src/a.py", "src/b.py", "src/c.py", "lib/x.py", "lib/y.py", "config.toml", "src", "lib"]


@st.composite
def _task_trees(draw: st.DrawFn) -> list[TaskScope]:
    tasks: list[TaskScope] = []
    for i in range(draw(st.integers(min_value=1, max_value=14))):
        earlier = [f"t{j}" for j in range(i)]
        parent = draw(st.sampled_from([None, *earlier])) if earlier else None
        deps = tuple(draw(st.lists(st.sampled_from(earlier), max_size=2, unique=True))) if earlier else ()
        touches = tuple(draw(st.lists(st.sampled_from(_PATHS), max_size=3, unique=True)))
        tasks.append(TaskScope(id=f"t{i}", parent_id=parent, touches=touches, component="loom-api", rank=i,
                               depends_on=deps))
    return tasks


def _has_cycle(deps: dict[str, list[str]]) -> bool:
    state: dict[str, int] = {}

    def visit(node: str) -> bool:
        if state.get(node) == 0:
            return True
        if state.get(node) == 1:
            return False
        state[node] = 0
        found = any(visit(dep) for dep in deps.get(node, ()))
        state[node] = 1
        return found

    return any(visit(node) for node in deps)


# Feature: loom-platform, Property 4: Overlapping file scope never produces a scheduling cycle
@EXAMPLES
@given(tasks=_task_trees())
def test_property_4_overlapping_scope_never_creates_a_cycle(tasks: list[TaskScope]) -> None:
    """Feature: loom-platform, Property 4: Overlapping file scope never produces a scheduling cycle."""
    graph = build(tasks)
    assert not _has_cycle(graph.dependencies)
    assert set(graph.dependencies) == {task.id for task in tasks}


# ---- Property 9 (task 6.9) -----------------------------------------------------------------

_CALL = st.tuples(st.integers(0, 3), st.integers(0, 2), st.integers(0, 1), st.integers(0, 20000),
                  st.integers(0, 20000))
_PRICE = st.decimals(min_value=Decimal("0"), max_value=Decimal("60"), places=4)


# Feature: loom-platform, Property 9: Cost roll-up is conserved across the agent/task/mission hierarchy
@EXAMPLES
@given(calls=st.lists(_CALL, max_size=40), input_price=_PRICE, output_price=_PRICE)
def test_property_9_cost_rollup_is_conserved(calls: list[tuple[int, int, int, int, int]],
                                             input_price: Decimal, output_price: Decimal) -> None:
    """Feature: loom-platform, Property 9: Cost roll-up is conserved across the agent/task/mission hierarchy."""
    priced = [(agent, task, mission, cost.call_cost_microcents(i, o, input_price, output_price))
              for agent, task, mission, i, o in calls]
    assert all(value is not None for *_, value in priced)
    total = sum(value for *_, value in priced)
    for level in (0, 1, 2):
        groups: dict[tuple[int, ...], int] = {}
        for row in priced:
            groups[row[: level + 1]] = groups.get(row[: level + 1], 0) + row[3]
        assert sum(groups.values()) == total
    by_agent: dict[int, int] = {}
    for agent, _task, _mission, value in priced:
        by_agent[agent] = by_agent.get(agent, 0) + value
    assert abs(cost.to_cents(total) - total / cost.MICRO) <= 1
    assert sum(by_agent.values()) == total


# ---- Property 1 (task 7.2) -----------------------------------------------------------------

WORKSPACE, PROJECT = Path("/workspace"), Path("/workspace/proj-a")
_SEGMENT = st.sampled_from(["a", "b.txt", "..", ".", "", "tasks", "proj-b", "docker.sock", "x y", "%2e%2e"])
_RAW = st.one_of(
    st.lists(_SEGMENT, max_size=6).map("/".join),
    st.lists(_SEGMENT, max_size=6).map(lambda parts: "/" + "/".join(parts)),
    st.lists(_SEGMENT, max_size=6).map(lambda parts: "/workspace/proj-a/" + "/".join(parts)),
    st.text(max_size=30),
)


# Feature: loom-platform, Property 1: Path validation is idempotent
@EXAMPLES
@given(raw=_RAW)
def test_property_1_path_validation_is_idempotent(raw: str) -> None:
    """Feature: loom-platform, Property 1: Path validation is idempotent."""
    kwargs = {"root": WORKSPACE, "project_root": PROJECT, "home": Path("/home/nobody")}
    first = is_valid_path(raw, **kwargs)
    assert is_valid_path(raw, **kwargs) is first
    if not first:
        return
    resolved = validate_path(raw, **kwargs)
    assert resolved == PROJECT or PROJECT in resolved.parents
    assert validate_path(str(resolved), **kwargs) == resolved


# ---- Property 7 (task 8.9) -----------------------------------------------------------------

_COUNT = st.integers(min_value=0, max_value=12)
_LIMITS = st.integers(min_value=1, max_value=12)
_USD = st.floats(min_value=0, max_value=50, allow_nan=False, allow_infinity=False)


# Feature: loom-platform, Property 7: Spawn and swarm-limit enforcement is sound
@EXAMPLES
@given(concurrent=_COUNT, max_concurrent=_LIMITS, depth=st.integers(1, 8), max_depth=st.integers(1, HARD_MAX_DEPTH),
       recent=_COUNT, max_rate=_LIMITS, spent=_USD, estimate=_USD, budget=st.one_of(st.none(), _USD))
def test_property_7_spawn_allowed_only_when_every_limit_holds(
    concurrent: int, max_concurrent: int, depth: int, max_depth: int, recent: int, max_rate: int,
    spent: float, estimate: float, budget: float | None,
) -> None:
    """Feature: loom-platform, Property 7: Spawn and swarm-limit enforcement is sound."""
    decision = _evaluate_limits(
        concurrent_agents=concurrent, max_concurrent_agents=max_concurrent, depth=depth, max_depth=max_depth,
        recent_spawns=recent, max_spawn_rate=max_rate, mission_spent_usd=spent, estimated_cost_usd=estimate,
        mission_budget_usd=budget)
    exceeded = [name for name, over, value in (
        ("max_concurrent_agents", concurrent >= max_concurrent, max_concurrent),
        ("max_depth", depth > max_depth, max_depth),
        ("max_spawn_rate", recent >= max_rate, max_rate),
        ("mission_budget_usd", budget is not None and spent + estimate > budget, budget),
    ) if over]
    assert decision.allowed is (not exceeded)
    if exceeded:
        assert decision.exceeded_limit == exceeded[0]
        expected = {"max_concurrent_agents": max_concurrent, "max_depth": max_depth,
                    "max_spawn_rate": max_rate, "mission_budget_usd": budget}[exceeded[0]]
        assert decision.limit_value == expected


# Feature: loom-platform, Property 7: Spawn and swarm-limit enforcement is sound
@EXAMPLES
@given(max_depth=st.integers(min_value=-3, max_value=10))
def test_property_7_depth_limit_outside_the_hard_cap_is_refused(max_depth: int) -> None:
    """Feature: loom-platform, Property 7: Spawn and swarm-limit enforcement is sound."""
    args = dict(concurrent_agents=0, max_concurrent_agents=5, depth=1, max_depth=max_depth, recent_spawns=0,
                max_spawn_rate=5, mission_spent_usd=0.0, estimated_cost_usd=0.0, mission_budget_usd=None)
    if 1 <= max_depth <= HARD_MAX_DEPTH:
        assert _evaluate_limits(**args).allowed is True
        return
    try:
        _evaluate_limits(**args)
    except ValidationFailed as err:
        assert err.field == "max_depth"
    else:
        raise AssertionError("a depth limit outside 1..HARD_MAX_DEPTH must be refused")

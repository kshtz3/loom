"""Property test for `planner.validate_plan` accounting of examined plan items."""
import re
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from conductor.orchestrator.planner import validate_plan
from tests.test_planner_invariants import comp_lists, items, junk

INDEX_RE = re.compile(r"^task (\d+)(?::|\s')")

list_plans = st.fixed_dictionaries(
    {"tasks": st.lists(items, max_size=45)},
    optional={"summary": st.one_of(st.text(max_size=8), junk)})


def _named_index(reason: Any) -> int:
    assert isinstance(reason, str) and reason.strip(), reason
    match = INDEX_RE.match(reason)
    assert match, reason
    return int(match.group(1))


# Feature: conductor-rebuild, Property 5: Every examined plan item is accepted or rejected with a reason
@settings(max_examples=100, deadline=None)
@given(data=list_plans, comps=comp_lists, max_tasks=st.integers(1, 25))
def test_every_examined_item_is_accepted_or_rejected(data: dict[str, Any], comps: list[str],
                                                      max_tasks: int) -> None:
    """**Validates: Requirements 24.1, 23.3**"""
    accepted, rejected = validate_plan(data, comps, max_tasks)
    examined = min(len(data["tasks"]), 2 * max_tasks)
    assert len(accepted) + len(rejected) == examined
    indices = [_named_index(reason) for reason in rejected]
    assert all(0 <= i < examined for i in indices), rejected
    assert len(set(indices)) == len(indices), rejected

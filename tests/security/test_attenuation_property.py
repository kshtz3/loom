"""Property 17: sub-agent permissions only narrow down a spawn chain (task 8.35)."""
from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from component_paths import use

use("loom-api", "loom-common")

from orchestrator.compiler import (  # noqa: E402
    PermissionAttenuationError,
    PermissionSet,
    attenuate_permissions,
    is_subset_permissions,
)

TOOLS = ["file_read", "file_list", "file_write", "shell", "git", "web_fetch"]
PATHS = [".", "loom-api", "loom-api/src", "loom-api/src/git", "loom-console", "docs", "docs/adr"]

permission_sets = st.builds(
    PermissionSet,
    tools=st.frozensets(st.sampled_from(TOOLS), min_size=1),
    paths=st.frozensets(st.sampled_from(PATHS), min_size=1),
    can_write=st.booleans(),
    can_network=st.booleans(),
    max_depth=st.integers(min_value=0, max_value=4),
)

EXAMPLES = settings(max_examples=200, deadline=None)


# Feature: loom-platform, Property 17: Sub-agent permissions only narrow down a spawn chain
@EXAMPLES
@given(root=permission_sets, asks=st.lists(permission_sets, min_size=3, max_size=3))
def test_property_17_clamped_three_level_chain_never_widens(root: PermissionSet, asks: list[PermissionSet]) -> None:
    """Feature: loom-platform, Property 17: Sub-agent permissions only narrow down a spawn chain."""
    chain = [root]
    for ask in asks:
        chain.append(attenuate_permissions(chain[-1], ask, strict=False))
    for parent, child in zip(chain, chain[1:]):
        assert child.tools <= parent.tools
        assert child.max_depth <= parent.max_depth
        assert not (child.can_write and not parent.can_write)
        assert not (child.can_network and not parent.can_network)
    for level in chain[1:]:
        assert level.tools <= root.tools
        assert level.max_depth <= root.max_depth
        assert not (level.can_write and not root.can_write)
        assert not (level.can_network and not root.can_network)


# Feature: loom-platform, Property 17: Sub-agent permissions only narrow down a spawn chain
@EXAMPLES
@given(root=permission_sets, asks=st.lists(permission_sets, min_size=3, max_size=3))
def test_property_17_strict_attenuation_accepts_only_subsets(root: PermissionSet, asks: list[PermissionSet]) -> None:
    """Feature: loom-platform, Property 17: Sub-agent permissions only narrow down a spawn chain."""
    parent = root
    for ask in asks:
        if is_subset_permissions(ask, parent):
            child = attenuate_permissions(parent, ask, strict=True)
            assert is_subset_permissions(child, parent)
            parent = child
        else:
            with pytest.raises(PermissionAttenuationError):
                attenuate_permissions(parent, ask, strict=True)


# Feature: loom-platform, Property 17: Sub-agent permissions only narrow down a spawn chain
@EXAMPLES
@given(root=permission_sets)
def test_property_17_default_child_loses_one_level_of_depth(root: PermissionSet) -> None:
    """Feature: loom-platform, Property 17: Sub-agent permissions only narrow down a spawn chain."""
    level = root
    for _ in range(3):
        nxt = attenuate_permissions(level, None)
        assert is_subset_permissions(nxt, level)
        assert nxt.max_depth == max(0, level.max_depth - 1)
        level = nxt

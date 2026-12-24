"""Unit tests for the headless Cline-Nemotron worker shard adapter (16.1)."""
from __future__ import annotations

import pytest

from tools.cline_worker import (
    PLACEHOLDER_KEY,
    ShardContract,
    ShardValidationError,
    build_headless_plan,
    validate_shards,
)


def _shard(sid: str, *files: str, max_steps: int = 12) -> ShardContract:
    return ShardContract(
        shard_id=sid,
        objective=f"Implement {sid}",
        files=files,
        rules=("Zero inline CSS",),
        verify_cmd="pytest -q",
        max_steps=max_steps,
    )


def test_build_headless_plan_routes_through_gateway_with_placeholder_key() -> None:
    plan = build_headless_plan(
        [_shard("s1", "src/a.py"), _shard("s2", "src/b.py")],
        gateway_url="http://loom-gateway:8000/",
    )
    assert len(plan) == 2
    for cmd in plan:
        assert cmd.argv[0] == "cline" and "-y" in cmd.argv
        assert cmd.env["OPENAI_BASE_URL"] == "http://loom-gateway:8000/v1"
        assert cmd.env["OPENAI_API_KEY"] == PLACEHOLDER_KEY
        assert cmd.require_cross_check is True


def test_validate_shards_rejects_overlap_and_exceeding_cap() -> None:
    with pytest.raises(ShardValidationError, match="overlaps"):
        validate_shards([_shard("s1", "src/shared.py"), _shard("s2", "src/shared.py")])

    with pytest.raises(ShardValidationError, match="between 1 and 5"):
        validate_shards([_shard(f"s{i}", f"src/f{i}.py") for i in range(6)])


def test_validate_shards_rejects_unsafe_paths_and_embedded_gateway_creds() -> None:
    with pytest.raises(ShardValidationError, match="unsafe"):
        validate_shards([_shard("s1", "../secret.env")])

    with pytest.raises(ShardValidationError, match="embedded credentials"):
        build_headless_plan([_shard("s1", "src/a.py")], gateway_url="http://user:pass@loom-gateway:8000")

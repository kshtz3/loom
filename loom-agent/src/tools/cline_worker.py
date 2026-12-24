"""Headless Cline-Nemotron CLI worker adapter with bounded disjoint shard validation.

Routes all inference exclusively through `loom-gateway` using placeholder tokens so
worker containers never hold real AI provider credentials (Rule 01).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import urlparse

MIN_SHARDS = 1
MAX_PARALLEL_SHARDS = 5
DEFAULT_MAX_STEPS = 20
PLACEHOLDER_KEY = "loom-gateway-managed"


class ShardValidationError(ValueError):
    """Raised when a shard plan violates bounded concurrency or disjoint file rules."""


@dataclass(frozen=True)
class ShardContract:
    """Mandatory 4-part delegation contract for a single Cline-Nemotron shard."""

    shard_id: str
    objective: str
    files: tuple[str, ...]
    rules: tuple[str, ...]
    verify_cmd: str
    model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    max_steps: int = DEFAULT_MAX_STEPS
    require_cross_check: bool = True


@dataclass(frozen=True)
class HeadlessCommand:
    """Sanitized command specification for running one headless worker shard."""

    shard_id: str
    argv: tuple[str, ...]
    env: dict[str, str]
    require_cross_check: bool


def _normalize_path(raw: str) -> str:
    cleaned = raw.replace("\\", "/").strip()
    if not cleaned or cleaned.startswith("/") or ".." in PurePosixPath(cleaned).parts:
        raise ShardValidationError(f"invalid or unsafe shard file path: {raw!r}")
    return str(PurePosixPath(cleaned))


def validate_gateway_url(gateway_url: str) -> str:
    """Ensure gateway URL is http/https without embedded credentials."""
    parsed = urlparse(gateway_url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ShardValidationError(f"invalid gateway_url: {gateway_url!r}")
    if parsed.username or parsed.password:
        raise ShardValidationError("gateway_url must not contain embedded credentials")
    return gateway_url.strip().rstrip("/")


def validate_shards(shards: list[ShardContract]) -> list[ShardContract]:
    """Validate bounded concurrency (1..5), 4-part contracts, and strictly disjoint files."""
    if not (MIN_SHARDS <= len(shards) <= MAX_PARALLEL_SHARDS):
        raise ShardValidationError(
            f"shard count must be between {MIN_SHARDS} and {MAX_PARALLEL_SHARDS}, got {len(shards)}"
        )
    seen_ids: set[str] = set()
    claimed_files: dict[str, str] = {}
    normalized: list[ShardContract] = []
    for shard in shards:
        sid = shard.shard_id.strip()
        if not sid or sid in seen_ids:
            raise ShardValidationError(f"duplicate or empty shard_id: {shard.shard_id!r}")
        if not shard.objective.strip() or not shard.verify_cmd.strip():
            raise ShardValidationError(f"shard {sid} missing objective or verify_cmd")
        if not shard.files:
            raise ShardValidationError(f"shard {sid} must declare at least one owned file")
        if not (1 <= shard.max_steps <= DEFAULT_MAX_STEPS):
            raise ShardValidationError(f"shard {sid} max_steps must be 1..{DEFAULT_MAX_STEPS}")
        norm_files = tuple(_normalize_path(p) for p in shard.files)
        for path in norm_files:
            owner = claimed_files.get(path)
            if owner is not None:
                raise ShardValidationError(f"file {path!r} overlaps between {owner!r} and {sid!r}")
            claimed_files[path] = sid
        seen_ids.add(sid)
        normalized.append(
            ShardContract(
                shard_id=sid,
                objective=shard.objective.strip(),
                files=norm_files,
                rules=tuple(r.strip() for r in shard.rules if r.strip()),
                verify_cmd=shard.verify_cmd.strip(),
                model=shard.model.strip() or "nvidia/nemotron-3.5-super-vl-120b-a12b",
                max_steps=shard.max_steps,
                require_cross_check=bool(shard.require_cross_check),
            )
        )
    return normalized


def build_prompt(shard: ShardContract) -> str:
    """Render the deterministic 4-part delegation prompt for headless execution."""
    files_block = "\n".join(f"- {p}" for p in shard.files)
    rules_block = "\n".join(f"- {r}" for r in shard.rules) if shard.rules else "- Obey AGENTS.md"
    return (
        f"OBJECTIVE:\n{shard.objective}\n\n"
        f"OWNED FILES (edit ONLY these):\n{files_block}\n\n"
        f"RULES (max {shard.max_steps} steps):\n{rules_block}\n\n"
        f"VERIFY & STOP:\n{shard.verify_cmd}\n"
    )


def build_headless_plan(
    shards: list[ShardContract],
    *,
    gateway_url: str,
    cline_bin: str = "cline",
) -> list[HeadlessCommand]:
    """Build zero-plaintext-key headless `cline -y` commands for a validated shard batch."""
    safe_gateway = validate_gateway_url(gateway_url)
    valid = validate_shards(shards)
    plan: list[HeadlessCommand] = []
    for shard in valid:
        env = {
            "OPENAI_BASE_URL": f"{safe_gateway}/v1",
            "OPENAI_API_KEY": PLACEHOLDER_KEY,
            "LOOM_SHARD_ID": shard.shard_id,
            "LOOM_MAX_STEPS": str(shard.max_steps),
        }
        argv = (
            cline_bin,
            "-y",
            "--model",
            shard.model,
            "--prompt",
            build_prompt(shard),
        )
        plan.append(
            HeadlessCommand(
                shard_id=shard.shard_id,
                argv=argv,
                env=env,
                require_cross_check=shard.require_cross_check,
            )
        )
    return plan

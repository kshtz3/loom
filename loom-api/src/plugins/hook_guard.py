"""Fail-closed static safety guard for plugin hooks (OWASP AST05 / AST10)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

ALLOWED_HOOK_EVENTS: frozenset[str] = frozenset({
    "task.created",
    "task.verified",
    "run.started",
    "run.finished",
    "pr.opened",
    "audit.exported",
})

_MUTABLE_URL_RE = re.compile(r"https?://|curl\s|wget\s|Invoke-WebRequest", re.IGNORECASE)
_SHELL_ESCAPE_RE = re.compile(r"\b(eval|exec|__import__|os\.system|subprocess\.Popen|rm\s+-rf)\b")
_SECRET_READ_RE = re.compile(r"os\.environ|LOOM_API_TOKEN|LOOM_ENCRYPTION_KEY|NVIDIA_API_KEY|\.env\b")


@dataclass(frozen=True)
class HookSpec:
    """Declarative metadata for a sandboxed plugin hook."""

    name: str
    event: str
    entrypoint: str
    content: str = ""
    timeout_seconds: int = 30
    network_allowed: bool = False


@dataclass(frozen=True)
class HookVerdict:
    """Safety audit decision for a single plugin hook."""

    name: str
    allowed: bool
    reasons: tuple[str, ...]


def validate_hook(spec: HookSpec, *, max_timeout_seconds: int = 120) -> HookVerdict:
    """Validate a plugin hook against event allowlist, timeout cap, and static AST05/AST10 rules."""
    reasons: list[str] = []
    if not spec.name.strip():
        reasons.append("hook name must be non-empty")
    if spec.event not in ALLOWED_HOOK_EVENTS:
        reasons.append(f"event '{spec.event}' is not in allowed hook events")
    if not spec.entrypoint.strip():
        reasons.append("hook entrypoint must be non-empty")
    if not (1 <= spec.timeout_seconds <= max_timeout_seconds):
        reasons.append(f"timeout_seconds must be between 1 and {max_timeout_seconds}")
    if spec.network_allowed:
        reasons.append("plugin hooks must run without outbound network access")
    if _MUTABLE_URL_RE.search(spec.content):
        reasons.append("hook fetches mutable external URLs at runtime (AST05)")
    if _SHELL_ESCAPE_RE.search(spec.content):
        reasons.append("hook contains forbidden dynamic execution or destructive shell pattern")
    if _SECRET_READ_RE.search(spec.content):
        reasons.append("hook references host secrets or environment variables")
    return HookVerdict(name=spec.name, allowed=not reasons, reasons=tuple(reasons))


def validate_hooks(specs: Iterable[HookSpec]) -> tuple[list[HookVerdict], bool]:
    """Audit a batch of plugin hooks; returns per-hook verdicts and overall pass boolean."""
    verdicts = [validate_hook(s) for s in specs]
    return verdicts, all(v.allowed for v in verdicts)

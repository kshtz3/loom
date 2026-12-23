"""SHA-256 tool schema and description pinning helpers for loom-mcp."""
from collections.abc import Mapping
import hashlib
import hmac
import json
from typing import Any
import unicodedata

from lib.errors import ValidationFailed
from lib.spec import ToolSpec

_ALLOWED_CONTROL_CHARS = frozenset({"\n", "\r", "\t"})


def ensure_no_hidden_control_chars(value: Any, *, field: str = "tool") -> None:
    """Reject hidden Unicode format/bidi characters or ASCII control chars in tool metadata."""
    if isinstance(value, str):
        for ch in value:
            if ch in _ALLOWED_CONTROL_CHARS:
                continue
            if unicodedata.category(ch) in {"Cf", "Cc"}:
                raise ValidationFailed(
                    f"Hidden or control character U+{ord(ch):04X} is forbidden in {field}",
                    field=field,
                )
        return
    if isinstance(value, Mapping):
        for k, v in value.items():
            ensure_no_hidden_control_chars(k, field=field)
            ensure_no_hidden_control_chars(v, field=field)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            ensure_no_hidden_control_chars(item, field=field)


def compute_tool_pin_hash(spec: ToolSpec) -> str:
    """Compute a canonical SHA-256 digest of a tool's name, group, description, schema, and risk class."""
    payload = {
        "name": spec.name,
        "group": spec.group,
        "description": spec.description,
        "input_schema": spec.input_schema,
        "risk_class": spec.risk_class,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_registry_pins(registry: Mapping[str, ToolSpec]) -> dict[str, str]:
    """Return a sorted mapping of tool name to SHA-256 pin hash for a tool registry."""
    return {name: compute_tool_pin_hash(spec) for name, spec in sorted(registry.items())}


def verify_tool_pin(spec: ToolSpec, expected_hash: str) -> bool:
    """Verify a ToolSpec matches its expected SHA-256 pin hash using constant-time comparison."""
    if not isinstance(expected_hash, str) or not expected_hash.strip():
        return False
    actual = compute_tool_pin_hash(spec)
    return hmac.compare_digest(actual, expected_hash.strip().lower())


def verify_registry_pins(
    registry: Mapping[str, ToolSpec],
    expected_pins: Mapping[str, str],
) -> list[str]:
    """Return tool names whose current schema/description pin mismatches or is missing."""
    mismatches: list[str] = []
    for name, spec in sorted(registry.items()):
        expected = expected_pins.get(name)
        if expected is None or not verify_tool_pin(spec, expected):
            mismatches.append(name)
    for name in sorted(expected_pins):
        if name not in registry and name not in mismatches:
            mismatches.append(name)
    return mismatches


def assert_registry_pins(
    registry: Mapping[str, ToolSpec],
    expected_pins: Mapping[str, str],
) -> None:
    """Raise ValidationFailed if any tool schema or description diverges from expected_pins."""
    mismatches = verify_registry_pins(registry, expected_pins)
    if mismatches:
        joined = ", ".join(mismatches)
        raise ValidationFailed(f"Tool schema pin mismatch for: {joined}", field="tool_pins")


__all__ = [
    "assert_registry_pins",
    "compute_registry_pins",
    "compute_tool_pin_hash",
    "ensure_no_hidden_control_chars",
    "verify_registry_pins",
    "verify_tool_pin",
]

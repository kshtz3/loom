"""Repository check: the Docker socket proxy in docker-compose.yml is CetusGuard with default-deny rules.

The compose file is not copied into any image, so this check runs on the host with the other repository
checks rather than in the loom-api container.
"""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN_ENDPOINTS = ("/archive", "/export", "/top", "/commit", "/build")


def _active_lines() -> list[str]:
    text = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    return [line for line in text.splitlines() if not line.lstrip().startswith("#")]


def test_compose_uses_cetusguard_with_default_deny_rules() -> None:
    lines = _active_lines()
    active_text = "\n".join(lines)
    assert "tecnativa/docker-socket-proxy" not in active_text
    assert "cetusguard:v1" in active_text
    assert "CETUSGUARD_RULES:" in active_text
    rule_lines = [line for line in lines if line.strip().startswith(("GET", "POST", "DELETE"))]
    assert rule_lines
    for forbidden in FORBIDDEN_ENDPOINTS:
        assert not any(forbidden in line for line in rule_lines)

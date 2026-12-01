"""Repository check: the Docker socket proxy in docker-compose.yml is CetusGuard with default-deny rules.

The compose file is not copied into any image, so this check runs on the host with the other repository
checks rather than in the loom-api container.
"""
from __future__ import annotations

import re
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


def _compiled_rules() -> list[tuple[set[str], "re.Pattern[str]"]]:
    """Expand the CetusGuard variables the way the rules use them (approximation of its rule.go values)."""
    names = {
        "%API_PREFIX_PING%": r"(?:/v[0-9.]+)?/_ping", "%API_PREFIX_VERSION%": r"(?:/v[0-9.]+)?/version",
        "%API_PREFIX_EVENTS%": r"(?:/v[0-9.]+)?/events", "%API_PREFIX_CONTAINERS%": r"(?:/v[0-9.]+)?/containers",
        "%API_PREFIX_IMAGES%": r"(?:/v[0-9.]+)?/images", "%API_PREFIX_NETWORKS%": r"(?:/v[0-9.]+)?/networks",
        "%CONTAINER_ID_OR_NAME%": r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", "%NETWORK_ID_OR_NAME%": r"[a-zA-Z0-9][a-zA-Z0-9_.-]*",
        "%IMAGE_ID_OR_REFERENCE%": r"[a-zA-Z0-9][a-zA-Z0-9_.:/@-]*",
    }
    rules = []
    for line in _active_lines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and parts[0].replace(",", "").isalpha() and parts[0].isupper():
            pattern = parts[1]
            for key, value in names.items():
                pattern = pattern.replace(key, value)
            rules.append((set(parts[0].split(",")), re.compile(pattern)))
    return rules


def test_allowlist_denies_archive_export_and_other_unlisted_calls() -> None:
    rules = _compiled_rules()
    assert len(rules) > 10

    def allowed(method: str, target: str) -> bool:
        return any(method in methods and rx.fullmatch(target) for methods, rx in rules)

    assert allowed("POST", "/v1.45/containers/abc123/start")
    for method, target in (("GET", "/containers/abc123/archive"), ("PUT", "/containers/abc123/archive"),
                           ("GET", "/containers/abc123/export"), ("POST", "/commit"), ("POST", "/build"),
                           ("GET", "/containers/abc123/top"), ("POST", "/containers/abc123/update"),
                           ("GET", "/secrets"), ("POST", "/swarm/init")):
        assert not allowed(method, target), (method, target)

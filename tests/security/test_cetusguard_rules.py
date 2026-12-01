"""CetusGuard allowlist: archive, export and the other copy-out or escalation calls are denied.

The rules are read from docker-compose.yml, expanded the same way the hygiene check expands them, and
every candidate request must fall through to the default deny.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from hygiene.tests.test_compose_cetusguard import _compiled_rules  # noqa: E402

CONTAINER = "0123456789ab"
DENIED = (
    ("GET", f"/containers/{CONTAINER}/archive"),
    ("HEAD", f"/containers/{CONTAINER}/archive"),
    ("PUT", f"/containers/{CONTAINER}/archive"),
    ("GET", f"/v1.45/containers/{CONTAINER}/archive?path=/etc"),
    ("GET", f"/containers/{CONTAINER}/export"),
    ("GET", f"/v1.45/containers/{CONTAINER}/export"),
    ("POST", "/commit"),
    ("POST", "/build"),
    ("GET", f"/containers/{CONTAINER}/top"),
    ("POST", f"/containers/{CONTAINER}/update"),
    ("POST", f"/containers/{CONTAINER}/attach"),
    ("GET", "/secrets"),
    ("POST", "/swarm/init"),
    ("GET", "/system/df"),
    ("GET", "/containers/../containers/x/archive"),
)


def _allowed(method: str, target: str) -> bool:
    return any(method in methods and rx.fullmatch(target) for methods, rx in _compiled_rules())


@pytest.mark.parametrize(("method", "target"), DENIED)
def test_copy_out_and_escalation_requests_are_denied(method: str, target: str) -> None:
    assert not _allowed(method, target)


def test_container_lifecycle_is_still_allowed() -> None:
    assert _allowed("POST", f"/v1.45/containers/{CONTAINER}/start")
    assert _allowed("GET", f"/containers/{CONTAINER}/json")


def test_no_rule_line_names_a_forbidden_endpoint() -> None:
    text = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    rules = [ln for ln in text.splitlines() if re.match(r"\s+(GET|POST|PUT|DELETE|HEAD)[A-Z,]*\s+%", ln)]
    assert rules
    for line in rules:
        assert not re.search(r"/(archive|export|commit|build)\b", line), line

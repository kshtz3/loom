"""Fixture tests for the Sonar suppression check."""
from __future__ import annotations

from pathlib import Path

import pytest

from hygiene import check_nosonar
from hygiene.common import load_limits

MARK = "NO" + "SONAR"
REGISTER = f"- {MARK} `src/a.py` S5443: private tmpfs of one container.\n"


@pytest.fixture
def limits() -> dict:
    return load_limits()


def write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def run(root: Path, limits: dict, source: str, register: str = REGISTER) -> list:
    write(root, ".agents/RULES.md", register)
    write(root, "src/a.py", source)
    return check_nosonar.check(root, limits)


def test_registered_suppression_with_reason_passes(tmp_path, limits):
    source = f'x = "/tmp"  # {MARK} S5443: private tmpfs of one container\n'
    assert run(tmp_path, limits, source) == []


def test_file_without_suppression_passes(tmp_path, limits):
    assert run(tmp_path, limits, "x = 1\n", register="") == []


def test_missing_register_entry_fails_with_line(tmp_path, limits):
    source = f'x = 1\ny = "/tmp"  # {MARK} S5443: private tmpfs of one container\n'
    found = run(tmp_path, limits, source, register="- other\n")
    assert [(f.path, f.line) for f in found] == [("src/a.py", 2)]


def test_entry_for_another_rule_does_not_cover(tmp_path, limits):
    source = f'x = 1  # {MARK} S1313: some literal that is only data\n'
    assert len(run(tmp_path, limits, source)) == 1


def test_missing_rule_key_or_short_reason_fails(tmp_path, limits):
    assert len(run(tmp_path, limits, f"x = 1  # {MARK}\n")) == 1
    assert len(run(tmp_path, limits, f"x = 1  # {MARK} review: fine\n")) == 1
    assert len(run(tmp_path, limits, f"x = 1  # {MARK} S5443: ok\n")) == 1


def test_repository_has_no_unregistered_suppression(limits):
    root = Path(__file__).resolve().parents[2]
    assert check_nosonar.check(root, limits) == []

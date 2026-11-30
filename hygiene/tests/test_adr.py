"""Fixture tests for the ADR presence check."""
from __future__ import annotations

from pathlib import Path

import pytest

from hygiene import check_adr
from hygiene.common import load_limits

REPO_ROOT = Path(__file__).resolve().parents[2]
FULL = "\n".join(f"## {n}\n\ntext\n" for n in
                 ["Context", "Decision", "Alternatives", "License notes", "Revisit trigger"])


@pytest.fixture
def limits() -> dict:
    data = load_limits()
    data["adr"]["required_count"] = 2
    return data


def write(root: Path, name: str, text: str) -> None:
    path = root / ".agents" / "adr" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def messages(root: Path, limits: dict) -> list[str]:
    return [f.message for f in check_adr.check(root, limits)]


def test_complete_adrs_pass(tmp_path, limits):
    write(tmp_path, "ADR-001-a.md", FULL)
    write(tmp_path, "ADR-002-b.md", FULL)
    write(tmp_path, "TEMPLATE.md", "# template\n")
    assert messages(tmp_path, limits) == []


def test_missing_adr_reported(tmp_path, limits):
    write(tmp_path, "ADR-001-a.md", FULL)
    assert messages(tmp_path, limits) == ["ADR-002 is missing"]


def test_missing_and_empty_sections_reported(tmp_path, limits):
    write(tmp_path, "ADR-001-a.md", FULL.replace("## Alternatives\n\ntext\n", ""))
    write(tmp_path, "ADR-002-b.md", FULL.replace("## Decision\n\ntext", "## Decision\n"))
    assert messages(tmp_path, limits) == ["missing section: Alternatives", "empty section: Decision"]


def test_missing_directory_reported(tmp_path, limits):
    assert messages(tmp_path, limits) == ["ADR directory is missing"]


def test_repository_adrs_pass_the_real_limits():
    assert check_adr.check(REPO_ROOT, load_limits()) == []

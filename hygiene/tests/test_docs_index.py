"""Fixture tests for the documentation index check."""
from __future__ import annotations

from pathlib import Path

import pytest

from hygiene import check_docs_index
from hygiene.common import load_limits

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def limits() -> dict:
    data = load_limits()
    data["docs_index"]["required_pages"] = ["a.md", "b.md"]
    data["docs_index"]["milestone_count"] = 1
    data["docs_index"]["roadmap_page"] = "docs/roadmap.md"
    return data


def write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def build(root: Path, index: str, b_text: str = "Owning milestone: M1\n") -> None:
    write(root, "docs/INDEX.md", index)
    write(root, "docs/a.md", "Owning milestone: M1\n")
    write(root, "docs/b.md", b_text)


def messages(root: Path, limits: dict) -> list[str]:
    return [f.message for f in check_docs_index.check(root, limits)]


def test_complete_index_passes(tmp_path, limits):
    build(tmp_path, "[A](a.md) [B](b.md#top) [ext](https://example.org)\n")
    assert messages(tmp_path, limits) == []


def test_roadmap_missing_field_fails(tmp_path, limits):
    build(tmp_path, "[A](a.md) [B](b.md)\n")
    write(tmp_path, "docs/roadmap.md", "## M0 Title\n\n- **Objectives:** x\n")
    found = messages(tmp_path, limits)
    assert "M0 lacks field 'Scope'" in found


def test_broken_link_reported_with_line(tmp_path, limits):
    build(tmp_path, "[A](a.md)\n[B](b.md)\n[gone](missing.md)\n")
    found = [f for f in check_docs_index.check(tmp_path, limits) if "broken" in f.message]
    assert [(f.path, f.line) for f in found] == [("docs/INDEX.md", 3)]


def test_unlisted_required_and_extra_pages_fail(tmp_path, limits):
    build(tmp_path, "[A](a.md)\n")
    write(tmp_path, "docs/extra.md", "x\n")
    found = messages(tmp_path, limits)
    assert "section not listed in index: b.md" in found
    assert any("not listed in the index" in m for m in found)


def test_stub_without_milestone_fails(tmp_path, limits):
    build(tmp_path, "[A](a.md) [B](b.md)\n", b_text="no marker\n")
    assert "page does not state its owning milestone" in messages(tmp_path, limits)


def test_links_inside_code_fences_are_ignored(tmp_path, limits):
    build(tmp_path, "[A](a.md) [B](b.md)\n```\n[x](nowhere.md)\n```\n")
    assert not any("broken" in m for m in messages(tmp_path, limits))


def test_repository_docs_pass_the_real_limits():
    assert check_docs_index.check(REPO_ROOT, load_limits()) == []

"""Fixture trees for the folder-structure check (BR-STRUCT-001)."""
from __future__ import annotations

from pathlib import Path

import pytest

from hygiene import check_layout
from hygiene.common import load_limits


@pytest.fixture
def limits() -> dict:
    return load_limits()


def touch(root: Path, name: str, text: str = "") -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def messages(root: Path, limits: dict) -> list[str]:
    return [f"{item.path}: {item.message}" for item in check_layout.check(root, limits)]


def good_tree(root: Path) -> None:
    touch(root, "loom-api/src/main.py")
    touch(root, "loom-api/src/lib/db.py")
    touch(root, "loom-api/src/lib/__init__.py", '"""Helpers."""\n')
    touch(root, "loom-api/docker/requirements.txt")
    touch(root, "loom-api/docker/Dockerfile")
    touch(root, "loom-api/tests/test_db.py")
    touch(root, "loom-api/README.md")
    touch(root, "loom-common/src/loom_common/errors.py")
    touch(root, "loom-common/README.md")
    touch(root, "loom-console/README.md")
    touch(root, "loom-console/src/main.js")
    touch(root, "loom-console/src/views/task-list.js")
    touch(root, "loom-console/index.html")
    touch(root, "scripts/backup_db.py")
    touch(root, "scripts/automation/loom_runner.py")


def test_flat_layout_passes(tmp_path, limits):
    good_tree(tmp_path)
    assert check_layout.check(tmp_path, limits) == []


def test_missing_readme_fails(tmp_path, limits):
    good_tree(tmp_path)
    (tmp_path / "loom-common" / "README.md").unlink()
    assert any("loom-common" in m and "README.md" in m for m in messages(tmp_path, limits))


def test_doubled_component_name_fails(tmp_path, limits):
    good_tree(tmp_path)
    touch(tmp_path, "loom-api/src/api/x.py")
    touch(tmp_path, "loom-api/src/loom/y.py")
    found = messages(tmp_path, limits)
    assert any("src/api" in m and "repeats" in m for m in found)
    assert any("src/loom:" in m for m in found)


def test_loose_file_in_src_root_fails(tmp_path, limits):
    good_tree(tmp_path)
    touch(tmp_path, "loom-api/src/helpers.py")
    assert any("helpers.py" in m and "loose" in m for m in messages(tmp_path, limits))


def test_second_manifest_fails_and_console_manifest_fails(tmp_path, limits):
    good_tree(tmp_path)
    touch(tmp_path, "loom-api/docker/requirements-dev.txt")
    touch(tmp_path, "loom-console/package.json")
    found = messages(tmp_path, limits)
    assert any("requirements" in m and "second" in m for m in found)
    # loom-console/package.json is the single allowed manifest for loom-console, so no finding.
    assert not any("package.json" in m for m in found)
    # A genuinely second manifest for loom-console must be flagged.
    touch(tmp_path, "loom-console/requirements.txt")
    found = messages(tmp_path, limits)
    assert any("package.json" in m and "second" in m for m in found) or \
        any("requirements.txt" in m and "second" in m for m in found)


def test_reexport_only_init_fails_but_implemented_init_passes(tmp_path, limits):
    good_tree(tmp_path)
    touch(tmp_path, "loom-api/src/models/__init__.py", 'from models.a import A\n__all__ = ["A"]\n')
    touch(tmp_path, "loom-api/src/lib/__init__.py", 'def run() -> None:\n    pass\n\n\n__all__ = ["run"]\n')
    found = messages(tmp_path, limits)
    assert any("models/__init__.py" in m for m in found)
    assert not any("lib/__init__.py" in m for m in found)


def test_word_boundary_mismatch_and_dashed_module_fail(tmp_path, limits):
    good_tree(tmp_path)
    touch(tmp_path, "loom-common/src/loom-common/x.py")
    touch(tmp_path, "loom-api/src/lib/bad-name.py")
    found = messages(tmp_path, limits)
    assert any("loom-common/src/loom-common" in m and "word boundaries" in m for m in found)
    assert any("bad-name.py" in m and "snake_case" in m for m in found)


def test_deep_nesting_fails(tmp_path, limits):
    good_tree(tmp_path)
    touch(tmp_path, "loom-api/src/lib/a/b/c/deep.py")
    assert any("deep.py" in m and "nests" in m for m in messages(tmp_path, limits))
    touch(tmp_path, "loom-api/src/lib/a/b/ok.py")
    assert not any("ok.py" in m for m in messages(tmp_path, limits))


def test_stray_component_entry_second_dockerfile_and_scripts_fail(tmp_path, limits):
    good_tree(tmp_path)
    touch(tmp_path, "loom-api/notes.txt")
    touch(tmp_path, "loom-api/docker/Dockerfile.dev")
    touch(tmp_path, "scripts/odd.py")
    found = messages(tmp_path, limits)
    assert any("notes.txt" in m for m in found)
    assert any("Dockerfile.dev" in m for m in found)
    assert any("scripts/odd.py" in m for m in found)

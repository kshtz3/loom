"""Task 8.18: Property 16 - Skill resource access is scope- and path-contained.

`skills.loader.load_skill_directory` reads resources only from the one-level-deep
`scripts/`, `references/` and `assets/` folders, rejects symlinks and nested folders,
and bounds file sizes. Pure function over a temp directory: no database.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from skills.loader import load_skill_directory  # noqa: E402
from skills.validator import SkillValidationError  # noqa: E402

SKILL_MD = """---
name: acme-resource
description: A skill with resources.
license: MIT
---
Body text.
"""


def _make_skill(root: Path, extra: dict[str, str] | None = None) -> Path:
    skill_dir = root / "acme-resource"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
    for folder in ("scripts", "references", "assets"):
        (skill_dir / folder).mkdir()
    (skill_dir / "scripts" / "run.sh").write_text("#!/bin/sh\necho hi", encoding="utf-8")
    (skill_dir / "references" / "spec.md").write_text("# spec", encoding="utf-8")
    (skill_dir / "assets" / "logo.png").write_bytes(b"\x89PNG")
    if extra:
        for rel, content in extra.items():
            p = skill_dir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
    return skill_dir


def test_loads_one_level_deep_resources() -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _make_skill(Path(tmp))
        loaded = load_skill_directory(skill_dir)
        names = {item.relative_path for item in loaded.resources}
        assert names == {"scripts/run.sh", "references/spec.md", "assets/logo.png"}
        assert all(item.kind in ("script", "reference", "asset") for item in loaded.resources)
        assert loaded.skill.name == "acme-resource"


def test_rejects_nested_folders() -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _make_skill(Path(tmp), {"scripts/sub/deep.sh": "x"})
        try:
            load_skill_directory(skill_dir)
        except SkillValidationError as exc:
            assert "nested folders" in exc.message
        else:
            raise AssertionError("expected nested folder rejection")


def test_rejects_symlinks() -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _make_skill(Path(tmp))
        target = Path(tmp) / "outside.txt"
        target.write_text("leaked", encoding="utf-8")
        link = skill_dir / "scripts" / "evil.sh"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            # Symlinks not supported on this host; skip the assertion path that needs them.
            return
        try:
            load_skill_directory(skill_dir)
        except SkillValidationError as exc:
            assert "regular file" in exc.message or "link" in exc.message
        else:
            raise AssertionError("expected symlink rejection")


def test_bounds_resource_size() -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _make_skill(Path(tmp))
        big = skill_dir / "scripts" / "big.sh"
        big.write_bytes(b"x" * (512 * 1024 + 1))
        try:
            load_skill_directory(skill_dir)
        except SkillValidationError as exc:
            assert "larger than" in exc.message
        else:
            raise AssertionError("expected oversize rejection")

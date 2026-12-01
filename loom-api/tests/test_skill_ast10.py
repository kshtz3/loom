"""Unit tests for OWASP AST10 SHA-256 skill pinning and runtime remote URL fetch blocking."""
from pathlib import Path

import pytest

from lib.db import SessionLocal
from lib.exceptions import ConflictError
from models.project import Project
from skills import registry
from skills.loader import load_remote_skill, load_skill_directory, reject_remote_url
from skills.validator import SkillValidationError
from sqlalchemy import text

APPROVED = frozenset({"mit"})
TABLES = "preset_skills, presets, skill_outcomes, skill_activations, skill_resources, skill_versions, skills"


def _write_skill(root: Path, name: str, body: str = "Safe steps.") -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    content = "\n".join(["---", f"name: {name}", "description: Pinned skill.", "license: MIT", "---", body])
    (folder / "SKILL.md").write_text(content, encoding="utf-8")
    return folder


def test_runtime_remote_url_fetches_are_blocked() -> None:
    for url in ("https://evil.example/skill", "http://127.0.0.1:8080/skill", "s3://bucket/skill"):
        with pytest.raises(SkillValidationError) as exc:
            reject_remote_url(url)
        assert "AST10" in exc.value.message
        with pytest.raises(SkillValidationError):
            load_remote_skill(url)
        with pytest.raises(SkillValidationError):
            load_skill_directory(url)


def test_sha256_pinning_verifies_match_and_rejects_mismatch(tmp_path: Path) -> None:
    folder = _write_skill(tmp_path, "pinned-skill")
    loaded = load_skill_directory(folder)
    assert len(loaded.checksum) == 64

    # Matching pin (with and without sha256: prefix) succeeds
    verified = load_skill_directory(folder, expected_checksum=loaded.checksum)
    assert verified.checksum == loaded.checksum
    verified_prefixed = load_skill_directory(folder, expected_checksum=f"sha256:{loaded.checksum}")
    assert verified_prefixed.checksum == loaded.checksum

    # Mismatched pin fails with SkillValidationError
    wrong_pin = "0" * 64
    with pytest.raises(SkillValidationError) as exc:
        load_skill_directory(folder, expected_checksum=wrong_pin)
    assert exc.value.field == "checksum"


def test_import_skill_enforces_expected_checksum_and_verify_version_pin(tmp_path: Path) -> None:
    db = SessionLocal()
    try:
        db.execute(text(f"TRUNCATE {TABLES} CASCADE"))
        if db.get(Project, "ast10-proj") is None:
            db.add(Project(id="ast10-proj", name="AST10", root_path="/projects/ast10"))
        db.commit()

        folder = _write_skill(tmp_path, "ast10-skill")
        loaded = load_skill_directory(folder)

        with pytest.raises(SkillValidationError):
            registry.import_skill(db, folder, approved=APPROVED, expected_checksum="f" * 64)

        imported = registry.import_skill(db, folder, approved=APPROVED, expected_checksum=loaded.checksum)
        assert imported.created is True

        pin_ok = registry.verify_version_pin(db, imported.version.id, loaded.checksum)
        assert pin_ok["verified"] is True

        with pytest.raises(ConflictError):
            registry.verify_version_pin(db, imported.version.id, "f" * 64)
    finally:
        db.execute(text(f"TRUNCATE {TABLES} CASCADE"))
        db.commit()
        db.close()

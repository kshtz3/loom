"""Tests for Task 8.20 & 8.21: in-house starter skills import and license-gate enablement."""
from pathlib import Path

import pytest
from sqlalchemy import text

from lib.db import SessionLocal
from skills import registry

STARTER_SKILLS = ("code-review", "tdd-loop", "git-safety", "migration-safety", "security-review")
TABLES = "skill_activations, skill_outcomes, skill_versions, skills"


@pytest.fixture
def db():
    s = SessionLocal()
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.commit()
    yield s
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.commit()
    s.close()


@pytest.mark.parametrize("skill_name", STARTER_SKILLS)
def test_starter_skill_imports_validates_and_is_enabled_in_house(db, skill_name: str) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    skill_dir = repo_root / "skills" / skill_name
    if not skill_dir.is_dir():
        skill_dir = Path("/app/skills") / skill_name
    assert skill_dir.is_dir(), f"Missing starter skill directory: {skill_dir}"

    result = registry.import_skill(db, skill_dir, in_house=True)
    enabled_skill = registry.set_enabled(db, result.skill.id, True)
    assert enabled_skill["name"] == skill_name
    assert enabled_skill["in_house"] is True
    assert enabled_skill["enabled"] is True
    assert enabled_skill["license"] == "in-house"

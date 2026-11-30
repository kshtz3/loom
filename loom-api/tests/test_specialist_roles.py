"""Tests for Task 8.23: specialist IDE and project-manager roles seeding and validation."""
import pytest
from sqlalchemy import select, text

from lib.db import SessionLocal
from models.agent import AgentRole
from registry import roles

EXPECTED_SPECIALIST = (
    "project-manager",
    "planner",
    "requirements-analyst",
    "researcher",
    "architect",
    "backend-engineer",
    "frontend-engineer",
    "database-engineer",
    "devops-engineer",
    "security-reviewer",
    "test-engineer",
    "code-reviewer",
    "independent-verifier",
    "documentation-writer",
    "git-operator",
    "ui-ux-designer",
    "browser-automation",
    "screenshot-analyst",
    "performance-engineer",
    "sonar-quality-fixer",
    "dependency-auditor",
    "release-manager",
    "incident-responder",
)


@pytest.fixture
def db():
    s = SessionLocal()
    yield s
    s.close()


def test_seed_default_roles_includes_all_specialist_roles(db) -> None:
    seeded = roles.seed_default_roles(db)
    db.commit()
    names = {r.name for r in seeded}
    for expected in EXPECTED_SPECIALIST:
        assert expected in names
        row = db.scalar(select(AgentRole).where(AgentRole.name == expected))
        assert row is not None
        assert row.risk_ceiling in roles.RISK_LEVELS

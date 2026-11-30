"""Unit tests for the agent role registry, schema validation, and default role seeder."""
import pytest
from sqlalchemy import delete, select

from lib.db import session_scope
from lib.exceptions import ValidationFailed
from models.agent import AgentRole
from registry.roles import (
    DEFAULT_ROLES,
    GLOBAL_ROLE_SCOPE,
    KNOWN_TOOL_GROUPS,
    create_custom_role,
    seed_default_roles,
    validate_role_spec,
)

EXPECTED_DEFAULT_NAMES = {
    "research",
    "architecture",
    "requirements",
    "backend",
    "frontend",
    "database",
    "infrastructure",
    "devops",
    "security",
    "testing",
    "performance",
    "documentation",
    "git_operations",
    "ui_ux",
    "browser_automation",
    "code_review",
    "verification",
}


@pytest.fixture
def clean_roles():
    """Remove all agent_roles rows before and after each DB test."""
    with session_scope() as session:
        session.execute(delete(AgentRole))
    yield
    with session_scope() as session:
        session.execute(delete(AgentRole))


def test_all_17_default_roles_valid() -> None:
    """Every shipped default role passes schema validation and matches the 17 required names."""
    assert len(DEFAULT_ROLES) == 17
    names = {spec["name"] for spec in DEFAULT_ROLES}
    assert names == EXPECTED_DEFAULT_NAMES
    for spec in DEFAULT_ROLES:
        normalized = validate_role_spec(spec)
        assert normalized["name"] == spec["name"]
        assert set(normalized["allowed_tool_groups"]).issubset(KNOWN_TOOL_GROUPS)
        assert normalized["risk_ceiling"] in ("low", "medium", "high")


@pytest.mark.parametrize(
    ("bad_field", "override"),
    [
        ("name", {"name": ""}),
        ("name", {"name": "Invalid Name!"}),
        ("name", {"name": "1leading_digit"}),
        ("name", {"name": "a"}),
        ("description", {"description": "   "}),
        ("allowed_tool_groups", {"allowed_tool_groups": ["files", "nonexistent_group"]}),
        ("allowed_tool_groups", {"allowed_tool_groups": "files"}),
        ("risk_ceiling", {"risk_ceiling": "critical"}),
        ("default_model_preset", {"default_model_preset": 123}),
    ],
)
def test_invalid_custom_roles_rejected_with_structured_error(bad_field: str, override: dict) -> None:
    """Invalid custom role definitions raise ValidationFailed naming the failing field."""
    payload = {
        "name": "custom_specialist",
        "description": "Valid description for a custom role.",
        "allowed_tool_groups": ["files", "tests"],
        "default_model_preset": "coding",
        "risk_ceiling": "medium",
        **override,
    }
    with pytest.raises(ValidationFailed) as exc_info:
        validate_role_spec(payload)
    err = exc_info.value
    assert err.code == "validation_failed"
    assert err.field == bad_field
    assert err.retryable is False
    assert err.message


def test_seed_default_roles_is_idempotent(clean_roles: None) -> None:
    """Calling seed_default_roles twice creates 17 rows once and preserves operator edits."""
    with session_scope() as session:
        first = seed_default_roles(session)
        assert len(first) == 40
        research_row = session.scalar(select(AgentRole).where(AgentRole.name == "research"))
        assert research_row is not None
        assert research_row.is_default is True
        research_row.description = "Edited by operator."

    with session_scope() as session:
        second = seed_default_roles(session)
        assert len(second) == 40
        all_global = list(
            session.scalars(select(AgentRole).where(AgentRole.scope_key == GLOBAL_ROLE_SCOPE))
        )
        assert len(all_global) == 40
        research_row = session.scalar(select(AgentRole).where(AgentRole.name == "research"))
        assert research_row is not None
        assert research_row.description == "Edited by operator."


def test_create_custom_role_persists_validated_role(clean_roles: None) -> None:
    """create_custom_role validates and stores a non-default role."""
    with session_scope() as session:
        row = create_custom_role(
            session,
            project_id=None,
            payload={
                "name": "release_manager",
                "description": "Coordinates release tags and changelog checks.",
                "allowed_tool_groups": ["git", "tasks", "messages"],
                "risk_ceiling": "medium",
            },
        )
        assert row.is_default is False
        assert row.name == "release_manager"
        assert row.allowed_tool_groups == ["git", "tasks", "messages"]

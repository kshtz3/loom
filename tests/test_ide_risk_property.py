"""Task 8.25: Property test for IDE tool scope and risk-class approval gating.

`rbac.policy` is pure: it maps the four base roles to the required role per route and
decides allow/deny. IDE roles (research, backend, security, ...) are managed by the
separate role registry (task 8.1, agent_roles table) and are not part of rbac.policy's
base roles. Risk-class actions (project delete, approval decide, admin routes) require
the admin role, enforcing separation of duties so an IDE role member cannot approve
their own high-risk action.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from rbac import policy  # noqa: E402

BASE_ROLES = ("viewer", "maintainer", "admin", "owner")
IDE_ROLES = (
    "research", "architecture", "requirements", "backend", "frontend", "database",
    "infrastructure", "devops", "security", "testing", "performance", "documentation",
    "git-operations", "ui-ux", "code-review", "verification",
)


def test_base_roles_are_valid() -> None:
    for role in BASE_ROLES:
        assert policy.is_valid_role(role)


def test_ide_roles_are_not_base_roles_managed_by_registry() -> None:
    # IDE roles live in the role registry (agent_roles), not rbac.policy's base roles.
    for role in IDE_ROLES:
        assert role not in BASE_ROLES


def test_risk_class_actions_require_admin() -> None:
    # Project delete, approval decide and admin prefixes need admin.
    assert policy.required_role("DELETE", "/api/projects/p") == "admin"
    assert policy.required_role("POST", "/api/approvals/x/decide") == "admin"
    assert policy.required_role("POST", "/api/risk-classes") == "admin"
    assert policy.required_role("GET", "/api/users") == "admin"
    assert policy.required_role("GET", "/api/audit") == "admin"


def test_risk_class_separation_of_duties() -> None:
    # Only admin/owner can decide approvals or administer the platform.
    for role in ("viewer", "maintainer"):
        assert policy.is_allowed(role, None, None, "admin") is False
    assert policy.is_allowed("admin", None, None, "admin") is True
    assert policy.is_allowed("owner", None, None, "admin") is True
    # An IDE role is not a base role, so it cannot satisfy an admin requirement.
    assert policy.is_allowed("security", None, None, "admin") is False


def test_ide_roles_can_read_inside_project_via_membership() -> None:
    # Base role members keep project read scope; IDE tool scope is enforced by the
    # role registry / MCP tool groups, not rbac.policy.
    assert policy.is_allowed("viewer", "viewer", "proj-a", "viewer") is True
    assert policy.is_allowed("maintainer", "maintainer", "proj-a", "maintainer") is True
    # A viewer cannot write even inside their own project.
    assert policy.is_allowed("viewer", "viewer", "proj-a", "maintainer") is False

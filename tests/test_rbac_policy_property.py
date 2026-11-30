"""Task 4.13: Unit tests for auth and RBAC edge cases.

`rbac.policy` is pure: no database, clock or network. Covers viewer/write/admin boundaries,
project membership, effective role, project extraction from path/query/body, and the
privileged-role shortcut.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from rbac import policy  # noqa: E402


def test_viewer_can_read_own_project_but_not_write() -> None:
    assert policy.is_allowed("viewer", "viewer", "proj-a", "viewer") is True
    assert policy.is_allowed("viewer", "viewer", "proj-a", "maintainer") is False
    assert policy.is_allowed("viewer", "maintainer", "proj-a", "maintainer") is True


def test_maintainer_cannot_act_outside_membership() -> None:
    assert policy.is_allowed("maintainer", None, "other-proj", "maintainer") is False
    assert policy.is_allowed("maintainer", None, "other-proj", "viewer") is False


def test_admin_and_owner_are_privileged_everywhere() -> None:
    for role in ("admin", "owner"):
        assert policy.is_allowed(role, None, "any-proj", "admin") is True
        assert policy.is_allowed(role, None, None, "admin") is True


def test_unknown_role_is_never_allowed() -> None:
    assert policy.is_allowed("viewer", "viewer", "p", "viewer") is True
    assert policy.is_allowed("viewer", "viewer", "p", "superadmin") is False
    assert policy.is_allowed("bogus", None, None, "viewer") is False


def test_required_role_reads_viewer_writes_maintainer_admin_platform() -> None:
    assert policy.required_role("GET", "/api/projects/p") == "viewer"
    assert policy.required_role("POST", "/api/projects/p/tasks") == "maintainer"
    assert policy.required_role("DELETE", "/api/projects/p") == "admin"
    assert policy.required_role("POST", "/api/projects/") == "admin"
    assert policy.required_role("POST", "/api/projects/p/archive") == "admin"
    assert policy.required_role("POST", "/api/approvals/x/decide") == "admin"
    assert policy.required_role("GET", "/api/audit") == "admin"


def test_effective_role_uses_membership_inside_project_global_outside() -> None:
    assert policy.effective_role("viewer", "maintainer", "p") == "maintainer"
    assert policy.effective_role("viewer", "maintainer", None) == "viewer"
    assert policy.effective_role("admin", None, "p") == "admin"


def test_project_id_from_path_and_query() -> None:
    assert policy.project_id_from("/api/projects/abc/tasks", None) == "abc"
    assert policy.project_id_from("/api/tasks/1", "query-proj") == "query-proj"
    assert policy.project_id_from("/api/meta", None) is None


def test_body_project_id_only_from_json_object() -> None:
    assert policy.body_project_id(b'{"project_id": "p"}', "application/json") == "p"
    assert policy.body_project_id(b'{"project_id": ""}', "application/json") is None
    assert policy.body_project_id(b'not json', "application/json") is None
    assert policy.body_project_id(b'{"project_id": "p"}', "text/plain") is None

"""Allowed-tools enforcement and worktree confinement."""
import os

import pytest
from hypothesis import given, strategies as st

from tools.permissions import TOOL_NAMES, PermissionDenied, Permissions
from tools.workspace import OutsideWorkspace, Workspace


def test_unlisted_tool_is_denied():
    with pytest.raises(PermissionDenied):
        Permissions(["file_read"]).check("shell", "ls")


def test_argument_scoped_entry_matches_only_that_argument():
    permissions = Permissions(["shell(pytest)", "git(diff)"])
    permissions.check("shell", "pytest")
    permissions.check("git", "diff")
    with pytest.raises(PermissionDenied):
        permissions.check("shell", "rm")
    with pytest.raises(PermissionDenied):
        permissions.check("git", "commit")


def test_malformed_and_unknown_entries_grant_nothing():
    permissions = Permissions(["", "shell(", "shell()", "docker", "root(ls)"])
    assert permissions.tool_names == []


def test_restrict_to_only_narrows():
    narrowed = Permissions(["shell", "file_read"]).restrict_to(["file_read", "git"])
    assert narrowed.tool_names == ["file_read"]
    with pytest.raises(PermissionDenied):
        narrowed.check("git", "status")


@given(st.lists(st.text(max_size=12), max_size=6), st.sampled_from(TOOL_NAMES), st.text(max_size=12))
def test_no_entry_for_a_tool_means_denied(entries, tool, detail):
    permissions = Permissions(e for e in entries)
    if tool not in permissions.tool_names:
        with pytest.raises(PermissionDenied):
            permissions.check(tool, detail)


def test_workspace_accepts_inside_and_rejects_outside(tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    space = Workspace(root)
    assert space.resolve("a/b.txt") == root.resolve() / "a" / "b.txt"
    for bad in ("../x", "/etc/passwd", str(tmp_path), "a/../../x", "bad\x00name"):
        with pytest.raises(OutsideWorkspace):
            space.resolve(bad)


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_symlink_escape_is_rejected(tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    (tmp_path / "secret.txt").write_text("s", encoding="utf-8")
    (root / "link").symlink_to(tmp_path / "secret.txt")
    with pytest.raises(OutsideWorkspace):
        Workspace(root).resolve("link")


def test_argument_check(tmp_path):
    space = Workspace(tmp_path)
    for fine in ("-v", "--flag", "src/a.py", "--opt=value", "--opt=src/x", ""):
        space.check_argument(fine)
    for bad in ("/etc/hosts", "../up", "--out=/tmp/x", "~/x", "a/../../b"):
        with pytest.raises(OutsideWorkspace):
            space.check_argument(bad)

"""Workspace path validation (BR-WS-002, D-08)."""
import os

import pytest

from lib.exceptions import ValidationFailed
from workspace.paths import is_valid_path, validate_path


@pytest.fixture
def layout(tmp_path):
    root = tmp_path / "workspaces"
    (root / "alpha" / "repo").mkdir(parents=True)
    (root / "beta" / "repo").mkdir(parents=True)
    return {"root": root, "alpha": root / "alpha", "beta": root / "beta", "tmp": tmp_path}


def test_accepts_relative_and_absolute_paths_inside_the_project(layout) -> None:
    kwargs = {"root": layout["root"], "project_root": layout["alpha"]}
    assert validate_path("repo", **kwargs) == (layout["alpha"] / "repo").resolve()
    assert validate_path(str(layout["alpha"] / "repo"), **kwargs) == (layout["alpha"] / "repo").resolve()


@pytest.mark.parametrize("raw", ["../beta/repo", "repo/../../beta", "repo\\..\\x", "", "   ", "a\x00b", "C:\\Windows"])
def test_rejects_traversal_and_malformed_input(layout, raw) -> None:
    with pytest.raises(ValidationFailed) as caught:
        validate_path(raw, root=layout["root"], project_root=layout["alpha"])
    assert caught.value.field == "path"


@pytest.mark.parametrize("raw", ["/", "/etc/passwd", "/var/run/docker.sock", "/workspaces-evil"])
def test_rejects_paths_outside_the_workspace_root(layout, raw) -> None:
    assert not is_valid_path(raw, root=layout["root"], project_root=layout["alpha"])


def test_rejects_workspace_root_itself_and_other_projects(layout) -> None:
    assert not is_valid_path(str(layout["root"]), root=layout["root"])
    assert not is_valid_path(str(layout["beta"] / "repo"), root=layout["root"], project_root=layout["alpha"])
    others = [layout["beta"]]
    assert not is_valid_path(str(layout["beta"] / "repo"), root=layout["root"], other_project_roots=others)
    assert is_valid_path(str(layout["alpha"] / "repo"), root=layout["root"], other_project_roots=others)


def test_rejects_docker_socket_inside_the_root(layout) -> None:
    sock = layout["alpha"] / "docker.sock"
    sock.touch()
    assert not is_valid_path(str(sock), root=layout["root"], project_root=layout["alpha"])


def test_rejects_home_directory(layout) -> None:
    home = layout["root"] / "alpha"
    assert not is_valid_path(str(home), root=layout["root"], home=home)
    assert is_valid_path(str(home / "repo"), root=layout["root"], home=home)


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symlinks unavailable")
def test_symlink_escaping_the_project_is_rejected(layout) -> None:
    link = layout["alpha"] / "escape"
    try:
        link.symlink_to(layout["tmp"], target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation not permitted")
    other = layout["alpha"] / "to-beta"
    other.symlink_to(layout["beta"], target_is_directory=True)
    for name in (link, other):
        assert not is_valid_path(str(name), root=layout["root"], project_root=layout["alpha"])


def test_decision_is_repeatable(layout) -> None:
    kwargs = {"root": layout["root"], "project_root": layout["alpha"]}
    inputs = ("repo", "../x", "/etc", str(layout["alpha"] / "repo"))
    first = [is_valid_path(raw, **kwargs) for raw in inputs]
    assert first == [is_valid_path(raw, **kwargs) for raw in inputs]

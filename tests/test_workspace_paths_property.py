"""Property 1: Path validation is idempotent (task 7.2).

`validate_path` / `is_valid_path` are pure decisions: the same input yields the same
accept or reject result on every call, and resolving an accepted path never escapes
the workspace or project root. No database or network is required.
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from workspace.paths import is_valid_path, validate_path  # noqa: E402

WORKSPACE = Path("/workspace")
PROJECT = Path("/workspace/proj-a")
OTHER = Path("/workspace/proj-b")


def _idempotent(raw: str, **kwargs) -> bool:
    first = is_valid_path(raw, root=WORKSPACE, project_root=PROJECT, **kwargs)
    second = is_valid_path(raw, root=WORKSPACE, project_root=PROJECT, **kwargs)
    assert first is second, f"non-idempotent result for {raw!r}"
    return first


def test_relative_project_path_is_idempotent_and_stays_inside_project() -> None:
    assert _idempotent("tasks/t-1/notes.txt")
    resolved = validate_path("tasks/t-1/notes.txt", root=WORKSPACE, project_root=PROJECT)
    text = resolved.as_posix()
    assert "proj-a" in text and "tasks/t-1/notes.txt" in text, text
    assert "proj-b" not in text, text


def test_absolute_path_outside_project_is_rejected_idempotently() -> None:
    assert not _idempotent("/etc/passwd")
    assert not _idempotent("/workspace/proj-b/secret.txt")  # another project


def test_parent_traversal_is_rejected_idempotently() -> None:
    assert not _idempotent("../outside.txt")
    assert not _idempotent("tasks/../../escape.txt")


def test_docker_socket_and_host_root_are_rejected_idempotently() -> None:
    assert not _idempotent("/var/run/docker.sock")
    assert not _idempotent("/")


def test_symlink_free_input_is_stable() -> None:
    for raw in ("a/b/c", "a//b", "./tasks/t-1.md", "tasks/t-1/"):
        _idempotent(raw)

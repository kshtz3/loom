"""Sandbox integration tests: cross-project isolation, worktree boundary, no Docker socket.

**Validates: Requirements 7.2, 7.3, 7.4** (sandbox hardening)
"""
import pytest

from lib.exceptions import ValidationFailed
from containers.spec import CreateRequest
from tests.containers_support import SLEEP, PROFILE, make_bed, exec_in

HOST_PATHS = ("/workspaces", "/projects", "/var/lib/docker", "/app", "/run/docker.sock")


def start_sandbox(bed, task: str = "t1"):
    """Create and start one sandbox for `task` and return the SDK container."""
    view = bed.manager.create(
        bed.project, PROFILE,
        CreateRequest(task_id=task, worktree=f"tasks/{task}", command=SLEEP),
    )
    bed.manager.start(bed.project, view["id"])
    return bed.client.containers.get(view["id"])


def test_cross_sandbox_isolation():
    """Two projects concurrently: no file readable across Sandboxes.

    Each sandbox mounts only its own task worktree subdirectory, so a container from project A
    can never see project B's files, nor another task worktree of its own project.
    """
    bed_a = make_bed()
    bed_b = make_bed()
    try:
        container_a = start_sandbox(bed_a)
        code, out = exec_in(container_a, ["cat", "/work/mine.txt"])
        assert code == 0, out
        assert "worktree one" in out

        container_b = start_sandbox(bed_b, "t2")
        code, out = exec_in(container_b, ["cat", "/work/secret.txt"])
        assert code == 0, out
        assert "worktree two" in out

        code, _ = exec_in(container_a, ["cat", f"/work/../../{bed_b.project}/tasks/t2/secret.txt"])
        assert code != 0
        code, _ = exec_in(container_a, ["cat", "/work/../t2/secret.txt"])
        assert code != 0
        code, _ = exec_in(container_b, ["cat", f"/work/../../{bed_a.project}/tasks/t1/mine.txt"])
        assert code != 0
    finally:
        bed_a.cleanup()
        bed_b.cleanup()


def test_sandbox_has_no_docker_socket():
    """No Docker socket inside a Sandbox (BR-SBX-001)."""
    bed = make_bed()
    try:
        container = start_sandbox(bed)
        code, _ = exec_in(container, ["test", "-S", "/var/run/docker.sock"])
        assert code != 0, "Docker socket must not be present inside a sandbox"
        code, _ = exec_in(container, ["test", "-e", "/var/run/docker_engine"])
        assert code != 0
    finally:
        bed.cleanup()


def test_sandbox_cannot_write_outside_worktree():
    """Denied write outside the Worktree: the root filesystem is read-only."""
    bed = make_bed()
    try:
        container = start_sandbox(bed)
        code, out = exec_in(container, ["sh", "-c", "echo hello > /work/newfile.txt && cat /work/newfile.txt"])
        assert code == 0, out
        assert "hello" in out
        for target in ("/etc/passwd", "/leak.txt", "/usr/leak.txt"):
            code, out = exec_in(container, ["sh", "-c", f"echo nope > {target}"])
            assert code != 0, f"{target} must not be writable: {out}"
    finally:
        bed.cleanup()


def test_sandbox_cannot_read_host_paths():
    """Denied read outside the Worktree: no host or control-plane path is mounted."""
    bed = make_bed()
    try:
        container = start_sandbox(bed)
        for path in HOST_PATHS:
            code, out = exec_in(container, ["test", "-e", path])
            assert code != 0, f"{path} must not exist inside a sandbox: {out}"
        code, out = exec_in(container, ["cat", "/proc/self/mountinfo"])
        assert code == 0, out
        assert "docker.sock" not in out
    finally:
        bed.cleanup()


def test_mount_path_rejection_outside_worktree():
    """Mount path rejection: a container may only mount its own worktree subpath."""
    bed = make_bed()
    try:
        with pytest.raises(ValidationFailed):
            bed.manager.create(
                bed.project, PROFILE,
                CreateRequest(
                    task_id="t1",
                    worktree=f"../{bed.project}/tasks/t1",
                    command=SLEEP,
                ),
            )
    finally:
        bed.cleanup()

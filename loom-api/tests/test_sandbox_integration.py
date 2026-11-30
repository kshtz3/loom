"""Sandbox integration tests: cross-project isolation, worktree boundary, no Docker socket.

**Validates: Requirements 7.2, 7.3, 7.4** (sandbox hardening)
"""
from lib.exceptions import ValidationFailed
from containers.spec import CreateRequest
from tests.containers_support import SLEEP, PROFILE, make_bed, exec_in


def test_cross_sandbox_isolation():
    """Two projects concurrently: no file readable across Sandboxes.

    Each sandbox mounts only its own project's worktree subdirectory, so a
    container from project A can never see project B's files.
    """
    bed_a = make_bed()
    bed_b = make_bed()
    try:
        # Sandbox A reads its own file.
        view_a = bed_a.manager.create(
            bed_a.project, PROFILE,
            spec.CreateRequest(task_id="t1", worktree="tasks/t1", command=SLEEP),
        )
        bed_a.manager.start(bed_a.project, view_a["id"])
        container_a = bed_a.client.containers.get(view_a["id"])
        code, out = exec_in(container_a, ["cat", "/work/mine.txt"])
        assert code == 0, out
        assert "worktree one" in out

        # Sandbox B reads its own file.
        view_b = bed_b.manager.create(
            bed_b.project, PROFILE,
            spec.CreateRequest(task_id="t1", worktree="tasks/t1", command=SLEEP),
        )
        bed_b.manager.start(bed_b.project, view_b["id"])
        container_b = bed_b.client.containers.get(view_b["id"])
        code, out = exec_in(container_b, ["cat", "/work/secret.txt"])
        assert code == 0, out
        assert "worktree two" in out

        # Sandbox A cannot reach sandbox B's worktree: it is not mounted.
        # /work is a bind mount of project A's subpath only.
        code, out = exec_in(container_a, ["cat", "/work/../../ltzz/tasks/t1/secret.txt"])
        assert code != 0

        # Sandbox B cannot reach sandbox A's worktree either.
        code, out = exec_in(container_b, ["cat", "/work/../../ltxx/tasks/t1/mine.txt"])
        assert code != 0
    finally:
        bed_a.cleanup()
        bed_b.cleanup()


def test_sandbox_has_no_docker_socket():
    """No Docker socket inside a Sandbox (BR-SBX-001)."""
    bed = make_bed()
    try:
        view = bed.manager.create(
            bed.project, PROFILE,
            spec.CreateRequest(task_id="t1", worktree="tasks/t1", command=SLEEP),
        )
        bed.manager.start(bed.project, view["id"])
        container = bed.client.containers.get(view["id"])
        # The socket must not exist inside the sandbox.
        code, out = exec_in(container, ["test", "-S", "/var/run/docker.sock"])
        assert code != 0, "Docker socket must not be present inside a sandbox"
        # Nor at the legacy socket name.
        code, out = exec_in(container, ["test", "-e", "/var/run/docker_engine"])
        assert code != 0
    finally:
        bed.cleanup()


def test_sandbox_cannot_write_outside_worktree():
    """Denied write outside the Worktree: read-only root filesystem."""
    bed = make_bed()
    try:
        view = bed.manager.create(
            bed.project, PROFILE,
            spec.CreateRequest(task_id="t1", worktree="tasks/t1", command=SLEEP),
        )
        bed.manager.start(bed.project, view["id"])
        container = bed.client.containers.get(view["id"])

        # Writing inside the worktree is allowed.
        code, out = exec_in(container, ["sh", "-c", "echo hello > /work/newfile.txt && cat /work/newfile.txt"])
        assert code == 0, out
        assert "hello" in out

        # Writing outside the worktree is denied (read-only root).
        code, out = exec_in(container, ["sh", "-c", "echo nope > /etc/passwd 2>&1"])
        assert code != 0
        code, out = exec_in(container, ["sh", "-c", "echo nope > /tmp/host_leak 2>&1"])
        # /tmp is a private tmpfs; writing there is container-local and fine,
        # but it cannot reach the host. The key assertion is that /etc is read-only.
        assert code != 0 or "Read-only" in out or "Permission denied" in out
    finally:
        bed.cleanup()


def test_sandbox_cannot_read_host_paths():
    """Denied read outside the Worktree: host paths are not mounted."""
    bed = make_bed()
    try:
        view = bed.manager.create(
            bed.project, PROFILE,
            spec.CreateRequest(task_id="t1", worktree="tasks/t1", command=SLEEP),
        )
        bed.manager.start(bed.project, view["id"])
        container = bed.client.containers.get(view["id"])
        # /etc/passwd, /proc and the host root are not available inside the sandbox.
        for path in ("/etc/passwd", "/proc/1/cmdline", "/"):
            code, out = exec_in(container, ["cat", path])
            assert code != 0, f"{path} should not be readable inside a sandbox: {out}"
    finally:
        bed.cleanup()


def test_mount_path_rejection_outside_worktree():
    """Mount path rejection: a container may only mount its own worktree subpath."""
    bed = make_bed()
    try:
        # A worktree belonging to another project is rejected.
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

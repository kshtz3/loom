"""Unit tests for the serialized rebase-and-verify merge queue (Task 12.1)."""
import os
import subprocess
import time
from pathlib import Path

from git.merge_queue import (
    MergeQueue,
    MergeQueueItem,
    VerificationResult,
    check_alembic_single_head,
    cleanup_stale_index_locks,
)


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@loom.local", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    (path / "README.md").write_text("init\n", encoding="utf-8")
    _git(path, "add", "README.md")
    _git(path, "commit", "-m", "initial commit")
    return path


def test_cleanup_stale_index_locks_removes_old_and_keeps_fresh(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    stale_root = repo / ".git" / "index.lock"
    stale_wt = repo / ".git" / "worktrees" / "wt-1" / "index.lock"
    fresh_wt = repo / ".git" / "worktrees" / "wt-2" / "index.lock"

    stale_wt.parent.mkdir(parents=True, exist_ok=True)
    fresh_wt.parent.mkdir(parents=True, exist_ok=True)
    stale_root.write_text("lock", encoding="utf-8")
    stale_wt.write_text("lock", encoding="utf-8")
    fresh_wt.write_text("lock", encoding="utf-8")

    now = time.time()
    old_mtime = now - 600.0
    os.utime(stale_root, (old_mtime, old_mtime))
    os.utime(stale_wt, (old_mtime, old_mtime))
    os.utime(fresh_wt, (now - 5.0, now - 5.0))

    removed = cleanup_stale_index_locks(repo, max_age_seconds=300.0, now=now)
    assert set(removed) == {stale_root, stale_wt}
    assert not stale_root.exists()
    assert not stale_wt.exists()
    assert fresh_wt.exists()


def test_check_alembic_single_head_hook(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "loom-api").mkdir(parents=True)
    (repo / "loom-api" / "alembic.ini").write_text("[alembic]\n", encoding="utf-8")

    def one_head_runner(args: list[str], cwd: Path, timeout: float) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 0, stdout="0018_head (head)\n", stderr="")

    ok = check_alembic_single_head(repo, runner=one_head_runner)
    assert ok.passed is True

    def two_heads_runner(args: list[str], cwd: Path, timeout: float) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 0, stdout="0018_a (head)\n0019_b (head)\n", stderr="")

    bad = check_alembic_single_head(repo, runner=two_heads_runner)
    assert bad.passed is False
    assert "expected exactly 1 alembic head" in bad.detail


def test_merge_queue_rebases_verifies_merges_and_cleans_worktree(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    wt_dir = tmp_path / "worktrees" / "t-1"
    wt_dir.parent.mkdir(parents=True, exist_ok=True)
    _git(repo, "worktree", "add", "-b", "task/t-1", str(wt_dir), "main")

    # Advance main with a non-conflicting commit
    (repo / "MAIN.txt").write_text("main\n", encoding="utf-8")
    _git(repo, "add", "MAIN.txt")
    _git(repo, "commit", "-m", "main change")

    # Advance task/t-1 in its worktree
    (wt_dir / "TASK.txt").write_text("task\n", encoding="utf-8")
    _git(wt_dir, "add", "TASK.txt")
    _git(wt_dir, "commit", "-m", "task change")

    # Drop a stale lock to verify cleanup runs before rebase
    stale = repo / ".git" / "index.lock"
    stale.write_text("stale", encoding="utf-8")
    old_ts = time.time() - 900.0
    os.utime(stale, (old_ts, old_ts))

    queue = MergeQueue(lock_max_age_seconds=300.0)
    queue.enqueue(MergeQueueItem(task_id="t-1", branch="task/t-1", repo_path=repo, worktree_path=wt_dir))
    results = queue.drain(verify_hooks=[lambda item: VerificationResult("unit", True, "ok")])

    assert len(results) == 1
    res = results[0]
    assert res.merged is True
    assert res.verification_passed is True
    assert res.worktree_cleaned is True
    assert str(stale) in res.cleaned_locks
    assert not stale.exists()
    assert not wt_dir.exists()
    assert (repo / "TASK.txt").is_file()
    assert (repo / "MAIN.txt").is_file()

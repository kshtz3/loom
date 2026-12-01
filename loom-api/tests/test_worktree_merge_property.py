"""Worktree isolation and deterministic merge-queue conflict handling (task 12.5).

Feature: loom-platform, Property 18: Concurrent worktrees stay isolated and only the conflicting Task is blocked
"""
import subprocess
import tempfile
import threading
from pathlib import Path

from hypothesis import HealthCheck, given, settings, strategies as st

from git.merge_queue import MergeQueue, MergeQueueItem

SHARED = "shared.txt"


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@loom.local", *args],
        cwd=str(cwd), capture_output=True, text=True, check=True,
    )
    return done.stdout


def _init(root: Path) -> Path:
    repo = root / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    (repo / SHARED).write_text("base line\n", encoding="utf-8")
    _git(repo, "add", SHARED)
    _git(repo, "commit", "-m", "base")
    return repo


def _add_worktree(repo: Path, root: Path, index: int) -> Path:
    path = root / f"wt-{index}"
    _git(repo, "worktree", "add", "-b", f"task/{index}", str(path), "main")
    return path


def _edit(path: Path, index: int, touches_shared: bool) -> None:
    if touches_shared:
        (path / SHARED).write_text(f"agent {index} line\n", encoding="utf-8")
    (path / f"own-{index}.txt").write_text(f"own {index}\n", encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-m", f"task {index}")


def _expected_merged(shares: list[bool]) -> list[bool]:
    seen_shared = False
    merged = []
    for touches in shares:
        merged.append(not (touches and seen_shared))
        seen_shared = seen_shared or touches
    return merged


@settings(max_examples=100, deadline=None, suppress_health_check=list(HealthCheck))
@given(shares=st.lists(st.booleans(), min_size=2, max_size=4))
def test_overlapping_worktrees_isolated_and_only_conflicts_blocked(shares: list[bool]) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        repo = _init(root)
        trees = [_add_worktree(repo, root, i) for i in range(len(shares))]
        threads = [threading.Thread(target=_edit, args=(trees[i], i, shares[i])) for i in range(len(shares))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        for i, tree in enumerate(trees):
            assert (tree / f"own-{i}.txt").read_text(encoding="utf-8") == f"own {i}\n"
            assert [p.name for p in tree.glob("own-*.txt")] == [f"own-{i}.txt"]
            expected = f"agent {i} line\n" if shares[i] else "base line\n"
            assert (tree / SHARED).read_text(encoding="utf-8") == expected
        queue = MergeQueue()
        for i, tree in enumerate(trees):
            queue.enqueue(MergeQueueItem(task_id=f"t{i}", branch=f"task/{i}", repo_path=repo, worktree_path=tree))
        results = queue.drain()
        assert [r.merged for r in results] == _expected_merged(shares)
        for result in results:
            assert result.merged or "rebase failed" in result.error
        assert not (repo / ".git" / "rebase-merge").exists()
        for i, merged in enumerate(_expected_merged(shares)):
            assert (repo / f"own-{i}.txt").exists() == merged

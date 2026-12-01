"""Serialized rebase-and-verify merge queue for task branches (Task 12.1).

Processes finished task branches one at a time under a queue lock:
1. Cleans up stale `.git/index.lock` files (both root and worktree locks).
2. Rebases the task branch onto the target integration branch (`NO_HOOKS`).
3. Runs verification gates (including the `alembic heads == 1` check hook).
4. Fast-forwards the target branch and garbage-collects the merged worktree.
"""
import logging
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from lib.exceptions import LoomError

if TYPE_CHECKING:
    from workspace.schema_lock import SchemaLock

logger = logging.getLogger(__name__)

DEFAULT_LOCK_MAX_AGE_SECONDS = 300.0
GIT_TIMEOUT_SECONDS = 120.0
NO_HOOKS = ("-c", "core.hooksPath=/dev/null")
COMMITTER = ("-c", "user.name=Loom", "-c", "user.email=loom@localhost")

CommandRunner = Callable[[list[str], Path, float], subprocess.CompletedProcess[str]]
VerifyHook = Callable[["MergeQueueItem"], "VerificationResult"]


class MergeQueueError(LoomError):
    """Raised when a merge queue git operation fails."""

    status_code = 502
    code = "merge_queue_failed"


@dataclass(frozen=True)
class VerificationResult:
    """Outcome of a single merge-queue verification hook."""

    name: str
    passed: bool
    detail: str = ""


@dataclass(frozen=True)
class MergeQueueItem:
    """One finished task branch waiting to be rebased and merged."""

    task_id: str
    branch: str
    repo_path: Path
    target_branch: str = "main"
    worktree_path: Path | None = None
    enqueued_at: float = field(default_factory=time.time)


@dataclass(frozen=True)
class MergeResult:
    """Result of processing one MergeQueueItem."""

    task_id: str
    branch: str
    target_branch: str
    merged: bool
    rebased_commit: str = ""
    error: str = ""
    cleaned_locks: tuple[str, ...] = ()
    verification_passed: bool = False
    worktree_cleaned: bool = False


def default_runner(args: list[str], cwd: Path, timeout: float = GIT_TIMEOUT_SECONDS) -> subprocess.CompletedProcess[str]:
    """Run a command inside `cwd` with captured output."""
    return subprocess.run(
        args,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _git(repo: Path, args: list[str], runner: CommandRunner, *, check: bool = True) -> subprocess.CompletedProcess[str]:
    cmd = ["git", *NO_HOOKS, *args]
    try:
        proc = runner(cmd, repo, GIT_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        raise MergeQueueError(f"git {args[0]} timed out", retryable=True) from None
    except OSError as exc:
        raise MergeQueueError(f"git could not be started: {type(exc).__name__}") from None
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip() or "unknown error"
        raise MergeQueueError(f"git {args[0]} failed: {detail}")
    return proc


def _index_lock_candidates(repo_path: Path) -> list[Path]:
    git_dir = repo_path / ".git"
    if not git_dir.is_dir():
        return []
    candidates = [git_dir / "index.lock"]
    worktrees_dir = git_dir / "worktrees"
    if worktrees_dir.is_dir():
        for entry in sorted(worktrees_dir.iterdir()):
            if entry.is_dir():
                candidates.append(entry / "index.lock")
    return candidates


def cleanup_stale_index_locks(
    repo_path: Path,
    *,
    max_age_seconds: float = DEFAULT_LOCK_MAX_AGE_SECONDS,
    now: float | None = None,
) -> list[Path]:
    """Remove `.git/index.lock` files older than `max_age_seconds`.

    Fresh lock files are preserved so active git processes are not interrupted.
    """
    current_time = time.time() if now is None else now
    removed: list[Path] = []
    for lock_path in _index_lock_candidates(repo_path):
        if not lock_path.is_file() or lock_path.is_symlink():
            continue
        age = current_time - lock_path.stat().st_mtime
        if max_age_seconds <= 0 or age >= max_age_seconds:
            lock_path.unlink(missing_ok=True)
            removed.append(lock_path)
            logger.warning("removed stale git lock file %s (age=%.1fs)", lock_path, age)
    return removed


def check_alembic_single_head(
    repo_path: Path,
    *,
    alembic_ini: str = "loom-api/alembic.ini",
    runner: CommandRunner = default_runner,
) -> VerificationResult:
    """Verify `alembic heads` reports exactly one linear head revision."""
    ini_path = repo_path / alembic_ini
    if not ini_path.is_file():
        return VerificationResult("alembic_single_head", True, f"skipped: {alembic_ini} not present")
    try:
        proc = runner(["alembic", "-c", alembic_ini, "heads"], repo_path, GIT_TIMEOUT_SECONDS)
    except OSError as exc:
        return VerificationResult("alembic_single_head", False, f"alembic failed to start: {exc}")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip() or "alembic heads failed"
        return VerificationResult("alembic_single_head", False, detail)
    heads = [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]
    if len(heads) != 1:
        return VerificationResult(
            "alembic_single_head",
            False,
            f"expected exactly 1 alembic head, found {len(heads)}: {', '.join(heads)}",
        )
    return VerificationResult("alembic_single_head", True, heads[0])


def _default_hooks(runner: CommandRunner) -> list[VerifyHook]:
    return [lambda item: check_alembic_single_head(item.repo_path, runner=runner)]


def _cleanup_merged_worktree(item: MergeQueueItem, runner: CommandRunner) -> bool:
    cleaned = False
    if item.worktree_path is not None and item.worktree_path.exists():
        proc = _git(item.repo_path, ["worktree", "remove", str(item.worktree_path)], runner, check=False)
        cleaned = proc.returncode == 0
    _git(item.repo_path, ["worktree", "prune"], runner, check=False)
    _git(item.repo_path, ["branch", "-d", item.branch], runner, check=False)
    return cleaned


class MergeQueue:
    """Thread-safe serialized rebase-and-verify queue for task branches."""

    def __init__(self, *, runner: CommandRunner = default_runner,
                 lock_max_age_seconds: float = DEFAULT_LOCK_MAX_AGE_SECONDS,
                 schema_lock: "SchemaLock | None" = None) -> None:
        self._schema_lock = schema_lock
        self._lock = threading.Lock()
        self._queue: deque[MergeQueueItem] = deque()
        self._runner = runner
        self._lock_max_age_seconds = lock_max_age_seconds

    def enqueue(self, item: MergeQueueItem) -> None:
        """Add a finished task branch to the serialized merge queue."""
        with self._lock:
            self._queue.append(item)

    def pending(self) -> list[MergeQueueItem]:
        """Return a snapshot of queued items in FIFO order."""
        with self._lock:
            return list(self._queue)

    def process_next(self, verify_hooks: list[VerifyHook] | None = None) -> MergeResult | None:
        """Pop and process the next item under the serialization lock."""
        with self._lock:
            if not self._queue:
                return None
            item = self._queue.popleft()
            return self._process_item(item, verify_hooks)

    def drain(self, verify_hooks: list[VerifyHook] | None = None) -> list[MergeResult]:
        """Process all queued items sequentially and return their MergeResults."""
        results: list[MergeResult] = []
        while True:
            result = self.process_next(verify_hooks)
            if result is None:
                break
            results.append(result)
        return results

    def _process_item(self, item: MergeQueueItem, verify_hooks: list[VerifyHook] | None) -> MergeResult:
        cleaned = cleanup_stale_index_locks(item.repo_path, max_age_seconds=self._lock_max_age_seconds)
        cleaned_paths = tuple(str(p) for p in cleaned)
        denied = self._schema_denied(item)
        if denied:
            return MergeResult(task_id=item.task_id, branch=item.branch, target_branch=item.target_branch,
                               merged=False, error=denied, cleaned_locks=cleaned_paths)
        try:
            return self._merge_item(item, verify_hooks, cleaned_paths)
        finally:
            if self._schema_lock is not None:
                self._schema_lock.release(item.task_id)

    def _schema_denied(self, item: MergeQueueItem) -> str:
        """Empty when the item may proceed. Schema changes need the `db-migration-owner` lock."""
        if self._schema_lock is None:
            return ""
        diff = _git(item.repo_path, ["diff", "--name-only", f"{item.target_branch}...{item.branch}"],
                    self._runner, check=False)
        changed = [line.strip() for line in (diff.stdout or "").splitlines() if line.strip()]
        try:
            self._schema_lock.require(item.task_id, changed)
        except LoomError as exc:
            return exc.message
        return ""

    def _merge_item(self, item: MergeQueueItem, verify_hooks: list[VerifyHook] | None,
                    cleaned_paths: tuple[str, ...]) -> MergeResult:
        rebase_err = self._rebase_branch(item)
        if rebase_err:
            return MergeResult(
                task_id=item.task_id,
                branch=item.branch,
                target_branch=item.target_branch,
                merged=False,
                error=rebase_err,
                cleaned_locks=cleaned_paths,
            )
        head_sha = _git(item.repo_path, ["rev-parse", item.branch], self._runner).stdout.strip()
        # The alembic single-head gate is mandatory: caller hooks run in addition to it, never instead.
        hooks = [*(verify_hooks or []), *_default_hooks(self._runner)]
        for hook in hooks:
            verdict = hook(item)
            if not verdict.passed:
                _git(item.repo_path, ["checkout", item.target_branch], self._runner, check=False)
                return MergeResult(
                    task_id=item.task_id,
                    branch=item.branch,
                    target_branch=item.target_branch,
                    merged=False,
                    rebased_commit=head_sha,
                    error=f"verification '{verdict.name}' failed: {verdict.detail}",
                    cleaned_locks=cleaned_paths,
                    verification_passed=False,
                )
        _git(item.repo_path, ["checkout", item.target_branch], self._runner)
        _git(item.repo_path, [*COMMITTER, "merge", "--ff-only", item.branch], self._runner)
        wt_cleaned = _cleanup_merged_worktree(item, self._runner)
        return MergeResult(
            task_id=item.task_id,
            branch=item.branch,
            target_branch=item.target_branch,
            merged=True,
            rebased_commit=head_sha,
            cleaned_locks=cleaned_paths,
            verification_passed=True,
            worktree_cleaned=wt_cleaned,
        )

    def _rebase_branch(self, item: MergeQueueItem) -> str:
        if item.worktree_path is not None and item.worktree_path.is_dir():
            cwd = item.worktree_path
            args = [*COMMITTER, "rebase", item.target_branch]
        else:
            cwd = item.repo_path
            args = [*COMMITTER, "rebase", item.target_branch, item.branch]
        proc = _git(cwd, args, self._runner, check=False)
        if proc.returncode != 0:
            _git(cwd, ["rebase", "--abort"], self._runner, check=False)
            _git(item.repo_path, ["checkout", item.target_branch], self._runner, check=False)
            detail = (proc.stderr or proc.stdout or "").strip() or "rebase conflict"
            return f"rebase failed: {detail}"
        return ""

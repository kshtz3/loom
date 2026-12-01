"""Ephemeral per-attempt databases, the db-migration-owner lock and the mandatory alembic gate (task 8.34)."""
import subprocess
import uuid
from pathlib import Path

import pytest
import redis
from sqlalchemy import create_engine, text

from config import settings
from git.merge_queue import MergeQueue, MergeQueueItem
from lib.exceptions import ConflictError, ValidationFailed
from lib.leases import LeaseStore
from workspace import attempt_db
from workspace.schema_lock import LOCK_NAME, SchemaLock, schema_paths, touches_schema


def test_names_are_stable_distinct_and_safe() -> None:
    ids = [f"att-{i}" for i in range(200)]
    names = [attempt_db.database_name(i) for i in ids]
    assert len(set(names)) == len(ids)
    assert names[0] == attempt_db.database_name("att-0")
    assert all(attempt_db.NAME_PATTERN.match(n) for n in names)
    assert attempt_db.database_name("x'; DROP DATABASE loom; --").startswith("app_attempt_")
    with pytest.raises(ValidationFailed):
        attempt_db.database_name("")


def test_only_prefixed_names_can_be_dropped() -> None:
    for bad in ("loom", "loom_test", "app_attempt_", "app_attempt_XYZ", 'app_attempt_000000000000"; --'):
        with pytest.raises(ValidationFailed):
            attempt_db._checked(bad)


def test_attempt_database_lifecycle_and_isolation() -> None:
    if not settings.database_url.startswith("postgresql"):
        pytest.skip("needs PostgreSQL")
    first, second = f"a-{uuid.uuid4().hex}", f"a-{uuid.uuid4().hex}"
    try:
        try:
            attempt_db.create_attempt_database(first)
        except Exception as exc:  # noqa: BLE001 - a role without CREATEDB skips instead of failing
            pytest.skip(f"cannot create databases: {type(exc).__name__}")
        attempt_db.create_attempt_database(second)
        with pytest.raises(ConflictError):
            attempt_db.create_attempt_database(first)
        engines = [create_engine(attempt_db.attempt_database_url(a)) for a in (first, second)]
        with engines[0].begin() as conn:
            conn.execute(text("CREATE TABLE t (n int)"))
            conn.execute(text("INSERT INTO t VALUES (1)"))
        with engines[1].connect() as conn:
            assert conn.execute(text("SELECT to_regclass('t')")).scalar() is None
        for engine in engines:
            engine.dispose()
        listed = attempt_db.list_attempt_databases()
        assert attempt_db.database_name(first) in listed and attempt_db.database_name(second) in listed
        assert attempt_db.database_name(first) in attempt_db.reap_orphans([second])
        assert attempt_db.database_name(first) not in attempt_db.list_attempt_databases()
        assert attempt_db.drop_attempt_database(second) is True
        assert attempt_db.drop_attempt_database(second) is False
    finally:
        attempt_db.drop_attempt_database(first)
        attempt_db.drop_attempt_database(second)


@pytest.fixture
def store():
    client = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=2)
    client.delete("loom:lock:" + LOCK_NAME)
    yield LeaseStore(client)
    client.delete("loom:lock:" + LOCK_NAME)
    client.close()


def test_schema_path_matching() -> None:
    assert touches_schema("loom-api/src/models/work.py")
    assert touches_schema("loom-api/migrations/versions/0021_x.py")
    assert not touches_schema("loom-api/src/routers/models.py")
    assert not touches_schema("loom-console/src/views/a.tsx")
    assert schema_paths(["a.py", "x/models/b.py"]) == ["x/models/b.py"]


def test_schema_lock_is_exclusive_reentrant_and_releasable(store) -> None:
    lock = SchemaLock(store)
    assert lock.require("task-a", ["README.md"]) is None and lock.holder() is None
    assert lock.require("task-a", ["loom-api/src/models/x.py"]) is not None
    assert lock.require("task-a", ["loom-api/migrations/v.py"]) is not None
    with pytest.raises(ConflictError) as err:
        lock.require("task-b", ["loom-api/src/models/y.py"])
    assert err.value.retryable is True
    assert lock.require("task-b", ["docs/a.md"]) is None
    assert lock.release("task-b") is False
    assert lock.release("task-a") is True
    assert lock.require("task-b", ["loom-api/src/models/y.py"]) is not None


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@loom.local", *args], cwd=str(cwd),
                   capture_output=True, text=True, check=True)


def _branch_repo(tmp_path: Path, changed: str) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    (repo / "README.md").write_text("x\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "init")
    _git(repo, "checkout", "-b", "task/t1")
    target = repo / changed
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("y\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "work")
    _git(repo, "checkout", "main")
    return repo


def _runner(heads: str):
    def run(args, cwd, timeout):
        if args[0] == "alembic":
            return subprocess.CompletedProcess(args, 0, stdout=heads, stderr="")
        return subprocess.run(args, cwd=str(cwd), capture_output=True, text=True, check=False)
    return run


def _with_alembic_ini(repo: Path) -> None:
    (repo / "loom-api").mkdir(exist_ok=True)
    (repo / "loom-api" / "alembic.ini").write_text("[alembic]\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "ini")
    _git(repo, "checkout", "task/t1")
    _git(repo, "rebase", "main")
    _git(repo, "checkout", "main")


def test_merge_queue_rejects_two_alembic_heads_even_with_custom_hooks(tmp_path: Path) -> None:
    repo = _branch_repo(tmp_path, "docs/a.md")
    _with_alembic_ini(repo)
    queue = MergeQueue(runner=_runner("0020_a (head)\n0021_b (head)\n"))
    queue.enqueue(MergeQueueItem(task_id="t1", branch="task/t1", repo_path=repo))
    from git.merge_queue import VerificationResult
    result = queue.drain(verify_hooks=[lambda item: VerificationResult("unit", True)])[0]
    assert result.merged is False and "alembic_single_head" in result.error
    assert not (repo / "docs" / "a.md").exists()


def test_merge_queue_accepts_one_alembic_head(tmp_path: Path) -> None:
    repo = _branch_repo(tmp_path, "docs/a.md")
    _with_alembic_ini(repo)
    queue = MergeQueue(runner=_runner("0020_a (head)\n"))
    queue.enqueue(MergeQueueItem(task_id="t1", branch="task/t1", repo_path=repo))
    assert queue.drain()[0].merged is True


def test_merge_queue_holds_schema_changes_while_another_attempt_owns_the_lock(tmp_path: Path, store) -> None:
    repo = _branch_repo(tmp_path, "loom-api/src/models/new.py")
    lock = SchemaLock(store)
    assert lock.acquire("other-task") is not None
    queue = MergeQueue(runner=_runner("0020_a (head)\n"), schema_lock=lock)
    queue.enqueue(MergeQueueItem(task_id="t1", branch="task/t1", repo_path=repo))
    held = queue.drain()[0]
    assert held.merged is False and "db-migration-owner" in held.error
    lock.release("other-task")
    queue.enqueue(MergeQueueItem(task_id="t1", branch="task/t1", repo_path=repo))
    assert queue.drain()[0].merged is True
    assert lock.holder() is None

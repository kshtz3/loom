"""Worktree manager against real git repositories in a temporary workspace."""
import subprocess
import uuid
from pathlib import Path

import pytest

from config import settings
from lib.db import SessionLocal
from lib.exceptions import ConflictError, NotFoundError, ValidationFailed
from models.project import Project
from models.work import Task
from models.worktree import Worktree
from workspace import worktrees as wt

PROJECT = "wt-proj"
OTHER = "wt-other"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "PATH": "/usr/local/bin:/usr/bin:/bin"}


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run([settings.git_binary, *args], cwd=cwd, env=GIT_ENV, check=True,
                          capture_output=True, text=True)
    return done.stdout.strip()


@pytest.fixture
def world(tmp_path):
    try:
        subprocess.run([settings.git_binary, "--version"], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git not installed")
    root = tmp_path / "workspaces"
    session = SessionLocal()
    for pid in (PROJECT, OTHER):
        row = session.get(Project, pid) or Project(id=pid, name=pid, root_path=f"/projects/{pid}")
        row.worktree_root, row.clone_status = str(root / pid), "cloned"
        session.add(row)
    session.commit()
    repo = root / PROJECT / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("one\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    session.info.update(root=root, repo=repo)
    yield session
    session.rollback()
    session.close()


def _task(db) -> str:
    task_id = "t-" + uuid.uuid4().hex[:10]
    db.add(Task(id=task_id, project_id=PROJECT, title="Work", status="claimed"))
    db.commit()
    return task_id


def _create(db, task_id, agent=None):
    return wt.create_worktree(db, task_id, agent, root=db.info["root"])


def test_creates_one_worktree_on_a_new_task_branch(world) -> None:
    task_id = _task(world)
    view = _create(world, task_id)
    repo = world.info["repo"]
    path = Path(view["path"])
    assert view["branch"] == f"task/{task_id}" and path == repo.parent / "worktrees" / task_id
    assert (path / "a.txt").read_text() == "one\n"
    assert _git(path, "rev-parse", "--abbrev-ref", "HEAD") == f"task/{task_id}"
    assert view["base_commit"] == _git(repo, "rev-parse", "HEAD")
    assert _create(world, task_id)["id"] == view["id"]


def test_existing_directory_or_foreign_branch_is_never_overwritten(world) -> None:
    repo = world.info["repo"]
    first, second = _task(world), _task(world)
    squat = repo.parent / "worktrees" / first
    squat.mkdir(parents=True)
    (squat / "keep.txt").write_text("mine")
    with pytest.raises(ConflictError):
        _create(world, first)
    assert (squat / "keep.txt").read_text() == "mine"
    _git(repo, "branch", f"task/{second}")
    with pytest.raises(ConflictError):
        _create(world, second)
    assert not (repo.parent / "worktrees" / second).exists()


def test_unsafe_ids_missing_tasks_and_uncloned_projects_are_rejected(world) -> None:
    for bad in ("../x", "a/b", "-rf", "", "a b"):
        with pytest.raises(ValidationFailed):
            wt.branch_name(bad)
    with pytest.raises(NotFoundError):
        _create(world, "t-missing")
    task_id = _task(world)
    world.get(Project, PROJECT).clone_status = "none"
    world.commit()
    with pytest.raises(ConflictError):
        _create(world, task_id)


def test_changes_are_attributed_and_commits_carry_task_trailers(world) -> None:
    task_id = _task(world)
    view = _create(world, task_id)
    path = Path(view["path"])
    (path / "b.txt").write_text("new")
    (path / "a.txt").write_text("two\n")
    seen = wt.changes(world, task_id, root=world.info["root"])
    assert {f["path"] for f in seen["files"]} == {"a.txt", "b.txt"} and seen["branch"] == view["branch"]
    done = wt.commit_changes(world, task_id, "add b", root=world.info["root"])
    assert done["commit"] == _git(path, "rev-parse", "HEAD")
    body = _git(path, "log", "-1", "--format=%an|%B")
    assert f"Loom-Task: {task_id}" in body and body.startswith("loom-agent|")
    after = wt.changes(world, task_id, root=world.info["root"])
    assert after["files"] == [] and [c["subject"] for c in after["commits"]] == ["add b"]
    with pytest.raises(ConflictError):
        wt.commit_changes(world, task_id, "again", root=world.info["root"])
    with pytest.raises(ValidationFailed):
        wt.commit_changes(world, task_id, "  ", root=world.info["root"])


def test_conflict_detection_names_files_and_leaves_checkouts_alone(world) -> None:
    task_id = _task(world)
    view = _create(world, task_id)
    repo, path = world.info["repo"], Path(view["path"])
    (path / "a.txt").write_text("task side\n")
    wt.commit_changes(world, task_id, "task edit", root=world.info["root"])
    clean = wt.check_conflicts(world, task_id, root=world.info["root"])
    assert clean["mergeable"] and clean["conflicts"] == [] and not clean["base_moved"]
    (repo / "a.txt").write_text("main side\n")
    _git(repo, "commit", "-q", "-am", "main edit")
    found = wt.check_conflicts(world, task_id, root=world.info["root"])
    assert not found["mergeable"] and found["conflicts"] == ["a.txt"] and found["base_moved"]
    assert world.query(Worktree).filter_by(task_id=task_id).one().status == "conflicted"
    assert (repo / "a.txt").read_text() == "main side\n" and _git(repo, "status", "--porcelain") == ""


def test_rollback_adds_revert_commits_and_is_not_repeated(world) -> None:
    task_id = _task(world)
    path = Path(_create(world, task_id)["path"])
    (path / "a.txt").write_text("changed\n")
    wt.commit_changes(world, task_id, "edit", root=world.info["root"])
    before = _git(path, "rev-list", "--count", "HEAD")
    result = wt.rollback(world, task_id, root=world.info["root"])
    assert len(result["reverted"]) == 1 and (path / "a.txt").read_text() == "one\n"
    assert int(_git(path, "rev-list", "--count", "HEAD")) == int(before) + 1
    with pytest.raises(ConflictError):
        wt.rollback(world, task_id, root=world.info["root"])
    (path / "a.txt").write_text("dirty\n")
    with pytest.raises(ConflictError):
        wt.rollback(world, task_id, root=world.info["root"])


def test_cleanup_protects_uncommitted_work_and_keeps_the_branch(world) -> None:
    task_id = _task(world)
    path = Path(_create(world, task_id)["path"])
    (path / "wip.txt").write_text("unsaved")
    with pytest.raises(ConflictError):
        wt.cleanup_worktree(world, task_id, root=world.info["root"])
    assert (path / "wip.txt").exists()
    result = wt.cleanup_worktree(world, task_id, force=True, root=world.info["root"])
    repo = world.info["repo"]
    assert result["status"] == "removed" and not path.exists()
    assert f"task/{task_id}" in _git(repo, "branch", "--list", f"task/{task_id}")
    assert wt.cleanup_worktree(world, task_id, root=world.info["root"])["status"] == "removed"
    again = _create(world, task_id)
    assert again["status"] == "active" and path.is_dir() and again["base_commit"] == result["base_commit"]


def test_cleanup_can_delete_a_fully_merged_branch(world) -> None:
    task_id = _task(world)
    _create(world, task_id)
    result = wt.cleanup_worktree(world, task_id, delete_branch=True, root=world.info["root"])
    assert result["branch_deleted"] is True
    assert _git(world.info["repo"], "branch", "--list", f"task/{task_id}") == ""


def test_worktree_cannot_land_in_another_projects_directory(world) -> None:
    task_id = _task(world)
    world.get(Project, PROJECT).worktree_root = str(world.info["root"] / OTHER)
    world.commit()
    with pytest.raises(ValidationFailed):
        _create(world, task_id)


def test_create_reaps_a_stale_index_lock_before_adding_the_worktree(world) -> None:
    import os
    import time

    repo = world.info["repo"]
    lock = repo / ".git" / "index.lock"
    lock.write_text("stale")
    old = time.time() - 3600
    os.utime(lock, (old, old))
    view = _create(world, _task(world))
    assert not lock.exists() and Path(view["path"]).is_dir()

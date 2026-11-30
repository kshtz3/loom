"""Unit tests for workspace.git_service against real temporary git repositories."""
import subprocess
import uuid
from pathlib import Path

import pytest

from approvals import service as approvals
from lib.db import SessionLocal
from lib.exceptions import ValidationFailed
from models.project import Project
from models.work import Task
from workspace import git_service

PROJECT = "git-svc-proj"


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout.strip()


@pytest.fixture
def git_world(tmp_path):
    """Create a temporary git repository and matching Project row in the test DB."""
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "Loom Test")
    _git(repo, "config", "user.email", "loom-test@example.com")
    (repo / "README.md").write_text("initial\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "initial commit")

    session = SessionLocal()
    proj = session.get(Project, PROJECT)
    if proj is None:
        proj = Project(id=PROJECT, name=PROJECT, root_path=str(repo))
    else:
        proj.root_path = str(repo)
    session.add(proj)
    session.commit()
    session.info["repo"] = repo
    yield session
    session.rollback()
    session.close()


def _make_task(db, status: str = "running") -> str:
    task_id = "t-" + uuid.uuid4().hex[:10]
    db.add(Task(id=task_id, project_id=PROJECT, title="Git work", status=status))
    db.commit()
    return task_id


def test_status_stage_commit_with_attribution_and_diff(git_world) -> None:
    """status, diff, stage, and commit work on the repo and attach Loom attribution trailers."""
    repo: Path = git_world.info["repo"]
    (repo / "README.md").write_text("initial\nupdated\n", encoding="utf-8")
    (repo / "new.txt").write_text("hello\n", encoding="utf-8")

    st = git_service.status(git_world, PROJECT)
    assert st["branch"] == "main"
    assert "README.md" in st["unstaged"]
    assert "new.txt" in st["untracked"]
    assert st["staged"] == []

    full_diff = git_service.diff(git_world, PROJECT)
    assert "+updated" in full_diff["diff"]
    filtered_diff = git_service.diff(git_world, PROJECT, path="README.md")
    assert "README.md" in filtered_diff["diff"]

    staged = git_service.stage(git_world, PROJECT, ["README.md", "new.txt"])
    assert staged["staged"] == ["README.md", "new.txt"]

    st_after_stage = git_service.status(git_world, PROJECT)
    assert set(st_after_stage["staged"]) == {"README.md", "new.txt"}

    task_id = _make_task(git_world)
    committed = git_service.commit(
        git_world,
        PROJECT,
        message="Apply changes",
        task_id=task_id,
        agent_id="agent-42",
        attempt_id="att-7",
    )
    assert len(committed["sha"]) >= 7

    log_body = _git(repo, "log", "-1", "--format=%B")
    assert "Apply changes" in log_body
    assert "Loom-Agent: agent-42" in log_body
    assert f"Loom-Task: {task_id}" in log_body
    assert "Loom-Attempt: att-7" in log_body

    recent = git_service.commits(git_world, PROJECT, limit=5)
    assert recent[0]["sha"] == committed["sha"]
    assert recent[0]["subject"] == "Apply changes"


def test_branch_create_and_delete(git_world) -> None:
    """branch_create checks out a new branch and branch_delete removes it after switching back."""
    repo: Path = git_world.info["repo"]
    created = git_service.branch_create(git_world, PROJECT, "feature/test-branch")
    assert created["branch"] == "feature/test-branch"

    listed = git_service.branches(git_world, PROJECT)
    assert listed["current"] == "feature/test-branch"
    assert any(b["name"] == "feature/test-branch" and b["current"] for b in listed["branches"])

    _git(repo, "checkout", "-q", "main")
    deleted = git_service.branch_delete(git_world, PROJECT, "feature/test-branch")
    assert deleted["deleted"] == "feature/test-branch"

    listed_after = git_service.branches(git_world, PROJECT)
    assert not any(b["name"] == "feature/test-branch" for b in listed_after["branches"])


def test_merge_conflict_aborts_blocks_task_and_reports_files(git_world) -> None:
    """Conflicting merge aborts cleanly, marks Task blocked, and returns conflicting files."""
    repo: Path = git_world.info["repo"]
    _git(repo, "checkout", "-q", "-b", "side-branch")
    (repo / "README.md").write_text("side change\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "side commit")

    _git(repo, "checkout", "-q", "main")
    (repo / "README.md").write_text("main change\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "main commit")

    task_id = _make_task(git_world, status="running")
    result = git_service.merge(git_world, PROJECT, source_branch="side-branch", task_id=task_id, actor="agent-1")

    assert result["merged"] is False
    assert result["aborted"] is True
    assert result["conflicts"] == ["README.md"]
    assert result["source_branch"] == "side-branch"
    # Working tree is clean after merge --abort
    assert _git(repo, "status", "--porcelain") == ""

    git_world.expire_all()
    task = git_world.get(Task, task_id)
    assert task is not None
    assert task.status == "blocked"


def test_revert_requires_granted_approval(git_world) -> None:
    """revert requests an Approval if omitted, rejects ungranted approvals, and executes when granted."""
    repo: Path = git_world.info["repo"]
    (repo / "README.md").write_text("bad change\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "bad commit")
    bad_sha = _git(repo, "rev-parse", "HEAD")

    pending = git_service.revert(git_world, PROJECT, commit_sha=bad_sha, actor="agent-1")
    assert pending["status"] == "approval_required"
    approval_id = pending["approval_id"]

    with pytest.raises(ValidationFailed):
        git_service.revert(git_world, PROJECT, commit_sha=bad_sha, approval_id=approval_id, actor="agent-1")

    approvals.decide(git_world, approval_id, "grant", decider="operator-1", reason="approved revert")

    reverted = git_service.revert(git_world, PROJECT, commit_sha=bad_sha, approval_id=approval_id, actor="operator-1")
    assert reverted["reverted"] == bad_sha
    assert len(reverted["sha"]) >= 7
    assert (repo / "README.md").read_text(encoding="utf-8") == "initial\n"

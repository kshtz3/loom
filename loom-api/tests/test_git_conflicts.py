"""Unit and route tests for git conflict parsing and resolution (Task 12.2)."""
import subprocess
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from git import conflicts
from lib.db import SessionLocal
from lib.exceptions import NotFoundError, ValidationFailed
from main import app
from models.identity import User
from models.project import Project
from models.work import Task
from rbac import accounts

PASSWORD = "correct-horse-battery"
PROJECT = "git-conf-proj"


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=check,
        capture_output=True,
        text=True,
    )


def _make_conflicted_repo(base_dir: Path) -> Path:
    repo = base_dir / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "Loom Test")
    _git(repo, "config", "user.email", "loom-test@example.com")
    (repo / "app.txt").write_text("header\nbase line\nfooter\n", encoding="utf-8")
    _git(repo, "add", "app.txt")
    _git(repo, "commit", "-q", "-m", "base")

    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "app.txt").write_text("header\ntheirs line\nfooter\n", encoding="utf-8")
    _git(repo, "add", "app.txt")
    _git(repo, "commit", "-q", "-m", "feature change")

    _git(repo, "checkout", "-q", "main")
    (repo / "app.txt").write_text("header\nours line\nfooter\n", encoding="utf-8")
    _git(repo, "add", "app.txt")
    _git(repo, "commit", "-q", "-m", "main change")

    merge_proc = _git(repo, "merge", "feature", check=False)
    assert merge_proc.returncode != 0
    return repo


def test_parse_standard_and_diff3_conflict_hunks() -> None:
    """parse_conflict_hunks parses 2-way and diff3 markers with 1-based line numbers."""
    text = (
        "top\n"
        "<<<<<<< HEAD\n"
        "our one\n"
        "||||||| merged common ancestors\n"
        "base one\n"
        "=======\n"
        "their one\n"
        ">>>>>>> feature\n"
        "middle\n"
        "<<<<<<< HEAD\n"
        "our two\n"
        "=======\n"
        "their two\n"
        ">>>>>>> branch-b\n"
        "bottom\n"
    )
    hunks = conflicts.parse_conflict_hunks(text)
    assert len(hunks) == 2

    assert hunks[0].base == "base one"
    assert hunks[0].ours == "our one"
    assert hunks[0].theirs == "their one"
    assert hunks[0].start_line == 2
    assert hunks[0].end_line == 8
    assert hunks[0].ours_label == "HEAD"
    assert hunks[0].theirs_label == "feature"

    assert hunks[1].base == ""
    assert hunks[1].ours == "our two"
    assert hunks[1].theirs == "their two"
    assert hunks[1].start_line == 10
    assert hunks[1].end_line == 14


def test_parse_conflict_hunks_clean_text() -> None:
    """Clean text without conflict markers produces an empty list."""
    assert conflicts.parse_conflict_hunks("line 1\nline 2\n") == []


def test_resolve_conflict_text_strategies() -> None:
    """resolve_conflict_text supports ours, theirs, both, and custom."""
    sample = "a\n<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> feat\nb\n"
    assert conflicts.resolve_conflict_text(sample, "ours") == "a\nours\nb\n"
    assert conflicts.resolve_conflict_text(sample, "theirs") == "a\ntheirs\nb\n"
    assert conflicts.resolve_conflict_text(sample, "both") == "a\nours\ntheirs\nb\n"
    assert conflicts.resolve_conflict_text(sample, "custom", custom_text="merged") == "a\nmerged\nb\n"
    assert conflicts.resolve_conflict_text(sample, "custom", custom_text="") == "a\nb\n"


def test_resolve_conflict_text_validation() -> None:
    """Invalid strategy or missing custom_text raises ValidationFailed."""
    sample = "<<<<<<< HEAD\na\n=======\nb\n>>>>>>> feat\n"
    with pytest.raises(ValidationFailed):
        conflicts.resolve_conflict_text(sample, "unknown")
    with pytest.raises(ValidationFailed):
        conflicts.resolve_conflict_text(sample, "custom", custom_text=None)


def test_list_and_resolve_conflict_file_in_repo(tmp_path: Path) -> None:
    """list_conflicts and resolve_conflict_file inspect, resolve, and stage unmerged files."""
    repo = _make_conflicted_repo(tmp_path)

    listed = conflicts.list_conflicts(repo)
    assert len(listed) == 1
    assert listed[0]["path"] == "app.txt"
    assert len(listed[0]["hunks"]) == 1
    assert listed[0]["hunks"][0]["ours"] == "ours line"
    assert listed[0]["hunks"][0]["theirs"] == "theirs line"

    result = conflicts.resolve_conflict_file(repo, "app.txt", "both")
    assert result["path"] == "app.txt"
    assert result["staged"] is True
    assert result["remaining_hunks"] == 0

    content = (repo / "app.txt").read_text(encoding="utf-8")
    assert content == "header\nours line\ntheirs line\nfooter\n"
    assert conflicts.list_conflicts(repo) == []

    status = _git(repo, "status", "--porcelain=v1").stdout
    assert "M  app.txt" in status


def test_resolve_conflict_file_rejects_traversal_and_missing(tmp_path: Path) -> None:
    """Path traversal and missing files or repos raise ValidationFailed / NotFoundError."""
    repo = _make_conflicted_repo(tmp_path)
    with pytest.raises(ValidationFailed):
        conflicts.resolve_conflict_file(repo, "../escape.txt", "ours")
    with pytest.raises(NotFoundError):
        conflicts.resolve_conflict_file(repo, "missing.txt", "ours")
    with pytest.raises(NotFoundError):
        conflicts.list_conflicts(tmp_path / "does-not-exist")


def test_git_conflict_routes_and_task_resume(tmp_path: Path) -> None:
    """GET /conflicts and POST /conflicts/resolve work end-to-end and resume blocked tasks."""
    repo = _make_conflicted_repo(tmp_path)
    session = SessionLocal()
    session.execute(delete(Task).where(Task.project_id == PROJECT))
    session.execute(delete(Project).where(Project.id == PROJECT))
    session.execute(delete(User).where(User.email == "git-conflicts@example.com"))
    session.commit()

    accounts.create_user(session, email="git-conflicts@example.com", password=PASSWORD, role="admin")
    session.add(Project(id=PROJECT, name="Git Conflicts", root_path=str(repo)))
    task_id = "t-" + uuid.uuid4().hex[:10]
    session.add(Task(id=task_id, project_id=PROJECT, title="Resolve conflict", status="blocked"))
    session.commit()

    try:
        client = TestClient(app)
        login = client.post("/api/auth/login", json={"email": "git-conflicts@example.com", "password": PASSWORD})
        assert login.status_code == 200, login.text
        headers = {"Authorization": "Bearer " + login.json()["access_token"]}

        listed = client.get(f"/api/projects/{PROJECT}/git/conflicts", headers=headers)
        assert listed.status_code == 200, listed.text
        payload = listed.json()
        assert payload["project_id"] == PROJECT
        assert len(payload["conflicts"]) == 1
        assert payload["conflicts"][0]["path"] == "app.txt"
        assert payload["conflicts"][0]["hunks"][0]["ours"] == "ours line"

        resolved = client.post(
            f"/api/projects/{PROJECT}/git/conflicts/resolve",
            headers=headers,
            json={"path": "app.txt", "strategy": "theirs", "task_id": task_id},
        )
        assert resolved.status_code == 200, resolved.text
        res_data = resolved.json()
        assert res_data["staged"] is True
        assert res_data["remaining_conflicts"] == 0
        assert res_data["task_resumed"] is True

        session.expire_all()
        updated_task = session.get(Task, task_id)
        assert updated_task is not None
        assert updated_task.status == "running"
    finally:
        session.rollback()
        session.execute(delete(Task).where(Task.project_id == PROJECT))
        session.execute(delete(Project).where(Project.id == PROJECT))
        session.execute(delete(User).where(User.email == "git-conflicts@example.com"))
        session.commit()
        session.close()

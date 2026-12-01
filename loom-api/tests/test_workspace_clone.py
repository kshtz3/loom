"""Repository clone: URL validation, server-side credentials, managed directory and recorded state."""
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import select, text

from config import settings
from credentials import service
from lib.db import SessionLocal
from lib.exceptions import ConflictError, ValidationFailed
from loom_common.ssrf import SsrfBlocked
from models.audit_log import AuditLog
from models.project import Project
from workspace import clone

KEY = "test-key-A-0123456789abcdef"
TOKEN = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
PROJECT = "clone-proj"
OTHER = "clone-other"
PUBLIC_URL = "https://git.example.com/org/repo.git"


async def _public(host: str, port: int) -> list[str]:
    return ["93.184.216.34"]


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "encryption_key", KEY)
    session = SessionLocal()
    session.execute(text("TRUNCATE credential_usage, credential_pool_members, credential_pools, credentials CASCADE"))
    root = tmp_path / "workspaces"
    for pid in (PROJECT, OTHER):
        row = session.get(Project, pid) or Project(id=pid, name=pid, root_path=f"/projects/{pid}")
        row.worktree_root = str(root / pid)
        row.clone_status, row.clone_error, row.repo_url, row.git_credential_id = "none", "", "", None
        session.add(row)
    session.commit()
    session.info["root"] = root
    yield session
    session.rollback()
    session.close()


class Recorder:
    def __init__(self, returncode: int = 0, stderr: str = "") -> None:
        self.calls: list[tuple[list[str], dict[str, str]]] = []
        self.returncode, self.stderr = returncode, stderr

    def __call__(self, args, env, timeout):
        self.calls.append((args, env))
        if self.returncode == 0:
            Path(args[-1]).mkdir(parents=True)
            (Path(args[-1]) / "README.md").write_text("x")
        return subprocess.CompletedProcess(args, self.returncode, "", self.stderr)


def _connect(db, runner, credential_id=None, url=PUBLIC_URL):
    return clone.connect_repository(db, PROJECT, url, credential_id, actor=None,
                                    root=db.info["root"], resolver=_public, runner=runner)


def test_clone_lands_in_the_managed_directory_and_records_state(db) -> None:
    runner = Recorder()
    view = _connect(db, runner)
    target = Path(db.info["root"]) / PROJECT / "repo"
    assert view["clone_status"] == "cloned" and view["repo_url"] == PUBLIC_URL and view["cloned_at"]
    assert runner.calls[0][0][-2:] == [PUBLIC_URL, str(target.resolve())] and (target / "README.md").exists()
    assert "http.followRedirects=false" in runner.calls[0][0]
    assert "GIT_CONFIG_VALUE_0" not in runner.calls[0][1]


def test_credential_reaches_git_only_through_the_environment(db) -> None:
    cred = service.create_credential(db, "github", TOKEN, {})["id"]
    runner = Recorder()
    view = _connect(db, runner, cred)
    args, env = runner.calls[0]
    assert TOKEN not in " ".join(args) and TOKEN not in str(view)
    assert "Authorization: Basic" in env["GIT_CONFIG_VALUE_0"] and env["GIT_CONFIG_KEY_0"] == "http.extraHeader"
    stored = db.get(Project, PROJECT)
    assert TOKEN not in stored.repo_url and stored.git_credential_id == cred


def test_failure_is_redacted_cleaned_up_and_recorded(db) -> None:
    cred = service.create_credential(db, "github", TOKEN, {})["id"]
    header = clone._auth_header(TOKEN)
    runner = Recorder(128, f"fatal: sent {header} and {TOKEN} to remote")
    with pytest.raises(clone.CloneFailed) as caught:
        _connect(db, runner, cred)
    assert TOKEN not in caught.value.message and "Basic " + header.split()[-1] not in caught.value.message
    project = db.get(Project, PROJECT)
    assert project.clone_status == "failed" and TOKEN not in project.clone_error
    assert not (Path(db.info["root"]) / PROJECT / "repo").exists()
    with SessionLocal() as s:
        targets = list(s.scalars(select(AuditLog.target).where(AuditLog.action == "project.clone")))
    assert targets and all(TOKEN not in t for t in targets)


@pytest.mark.parametrize("url", ["https://user:pw@git.example.com/r.git", "file:///etc", "ssh://git@host/r.git",
                                 "http://127.0.0.1/r.git", "http://169.254.169.254/x"])
def test_unsafe_urls_are_blocked_before_any_git_call(db, url) -> None:
    runner = Recorder()
    with pytest.raises(SsrfBlocked):
        _connect(db, runner, url=url)
    assert runner.calls == []


def test_empty_url_and_non_git_credential_are_rejected(db) -> None:
    with pytest.raises(ValidationFailed):
        _connect(db, Recorder(), url=" ")
    cred = service.create_credential(db, "openai", "sk-test-0123456789ABCDWXYZ", {})["id"]
    with pytest.raises(ValidationFailed):
        _connect(db, Recorder(), cred)


def test_non_empty_directory_and_foreign_worktree_root_are_refused(db) -> None:
    target = Path(db.info["root"]) / PROJECT / "repo"
    target.mkdir(parents=True)
    (target / "keep.txt").write_text("x")
    with pytest.raises(ConflictError):
        _connect(db, Recorder())
    assert (target / "keep.txt").exists()
    db.get(Project, PROJECT).worktree_root = str(Path(db.info["root"]) / OTHER)
    db.commit()
    with pytest.raises(ValidationFailed):
        _connect(db, Recorder())


def test_real_git_clone_of_a_local_repository(tmp_path, monkeypatch) -> None:
    git = settings.git_binary
    try:
        subprocess.run([git, "--version"], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git not installed")
    source = tmp_path / "source"
    source.mkdir()
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "PATH": clone.SAFE_PATH}
    for cmd in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "init"]):
        subprocess.run([git, *cmd], cwd=source, env=env, check=True, capture_output=True)
    monkeypatch.setattr(clone, "ALLOWED_PROTOCOLS", "file")
    target = tmp_path / "out" / "repo"
    target.parent.mkdir()
    clone.clone_repository(source.as_uri(), target)
    assert (target / ".git").is_dir()
    assert "extraheader" not in (target / ".git" / "config").read_text().lower()

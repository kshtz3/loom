"""Connect a repository by URL: validate, then clone into the project's managed directory (BR-WS-002.4).

The clone URL is checked with `loom_common.ssrf` and must carry no credentials. When a Git credential
is bound, its secret is decrypted here, handed to git through the process environment as an HTTP
header and never written to the URL, `.git/config`, the database, the audit log or any log line.
Git cannot be pinned to the address that the SSRF check resolved, so redirects are disabled and only
http and https are allowed. Nothing outside the project's own directory is touched.
"""
import asyncio
import base64
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from config import settings
from credentials import crypto
from lib.exceptions import ConflictError, LoomError, NotFoundError, ValidationFailed
from lib.timeutil import iso, utcnow
from loom_common.redaction import MASK, redact_text
from loom_common.ssrf import Resolver, SsrfPolicy, system_resolver, validate_target
from models.credential import Credential
from models.project import Project
from services import audit
from workspace.paths import validate_path

REPO_DIRNAME = "repo"
GIT_PROVIDERS = frozenset({"git", "github", "gitlab", "bitbucket"})
ALLOWED_PROTOCOLS = "http:https"
TOKEN_USERNAME = "x-access-token"
MAX_ERROR_LENGTH = 500
SAFE_PATH = "/usr/local/bin:/usr/bin:/bin"

GitRunner = Callable[[list[str], dict[str, str], float], subprocess.CompletedProcess]


class CloneFailed(LoomError):
    """Git could not clone the repository. The message is redacted."""

    status_code = 502
    code = "clone_failed"


def validate_clone_url(url: str, policy: SsrfPolicy | None = None,
                       resolver: Resolver = system_resolver) -> str:
    """Return the URL when it is a public http(s) URL without credentials, else raise SsrfBlocked."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValidationFailed("repository URL is required", field="repo_url")
    asyncio.run(validate_target(cleaned, policy or SsrfPolicy(), resolver, trust_listed=True))
    return cleaned


def _auth_header(secret: str) -> str:
    pair = base64.b64encode(f"{TOKEN_USERNAME}:{secret}".encode()).decode("ascii")
    return f"Authorization: Basic {pair}"


def _git_env(secret: str | None) -> dict[str, str]:
    env = {"PATH": SAFE_PATH, "HOME": tempfile.gettempdir(), "GIT_TERMINAL_PROMPT": "0",
           "GIT_ALLOW_PROTOCOL": ALLOWED_PROTOCOLS, "LC_ALL": "C"}
    if secret:
        env.update({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader",
                    "GIT_CONFIG_VALUE_0": _auth_header(secret)})
    return env


def _run_git(args: list[str], env: dict[str, str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run([settings.git_binary, *args], env=env, capture_output=True, text=True,
                          timeout=timeout, check=False)


def _scrub(text: str, secret: str | None) -> str:
    if secret:
        text = text.replace(_auth_header(secret), MASK).replace(secret, MASK)
        text = text.replace(base64.b64encode(f"{TOKEN_USERNAME}:{secret}".encode()).decode("ascii"), MASK)
    return redact_text(text).strip()[:MAX_ERROR_LENGTH]


def clone_repository(url: str, target: Path, secret: str | None = None, runner: GitRunner = _run_git,
                     timeout: float | None = None) -> None:
    """Run `git clone` into `target`. Raises CloneFailed with a redacted message."""
    args = ["-c", "http.followRedirects=false", "-c", "protocol.version=2", "clone", "--quiet",
            "--no-tags", "--", url, str(target)]
    try:
        result = runner(args, _git_env(secret), timeout or settings.git_clone_timeout_seconds)
    except subprocess.TimeoutExpired:
        raise CloneFailed("git clone timed out", field="repo_url", retryable=True) from None
    except OSError as exc:
        raise CloneFailed(f"git could not be started: {type(exc).__name__}") from None
    if result.returncode != 0:
        detail = _scrub(result.stderr or result.stdout or "", secret)
        raise CloneFailed(f"git clone failed: {detail or 'unknown error'}", field="repo_url")


def _git_secret(db: Session, credential_id: str | None) -> str | None:
    if not credential_id:
        return None
    row = db.get(Credential, credential_id)
    if row is None:
        raise NotFoundError(f"credential {credential_id} not found")
    if row.provider.lower() not in GIT_PROVIDERS:
        raise ValidationFailed(f"credential provider must be one of {sorted(GIT_PROVIDERS)}",
                               field="credential_id")
    return crypto.decrypt(row.encrypted_secret)


def managed_directory(db: Session, project: Project, root: Path | str) -> Path:
    """The project's clone directory, validated against the workspace root and other projects."""
    others = [r for r in db.scalars(select(Project.worktree_root).where(Project.id != project.id)) if r]
    base = validate_path(project.worktree_root, root=root, other_project_roots=others)
    return validate_path(REPO_DIRNAME, root=root, project_root=base, other_project_roots=others)


def _prepare(target: Path) -> None:
    if target.exists() and any(target.iterdir()):
        raise ConflictError("the project's repository directory is not empty", field="repo_url")
    target.parent.mkdir(parents=True, exist_ok=True)


def _view(project: Project) -> dict:
    return {"project_id": project.id, "repo_url": project.repo_url, "clone_status": project.clone_status,
            "clone_error": project.clone_error, "git_credential_id": project.git_credential_id,
            "cloned_at": iso(project.cloned_at)}


def connect_repository(db: Session, project_id: str, repo_url: str, credential_id: str | None = None,
                       actor: str | None = None, *, root: Path | str | None = None,
                       policy: SsrfPolicy | None = None, resolver: Resolver = system_resolver,
                       runner: GitRunner = _run_git) -> dict:
    """Clone `repo_url` into the project's managed directory and record the outcome."""
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"project {project_id} not found")
    url = validate_clone_url(repo_url, policy, resolver)
    secret = _git_secret(db, credential_id)
    target = managed_directory(db, project, root or settings.workspaces_root)
    _prepare(target)
    project.repo_url, project.git_credential_id = url, credential_id
    project.clone_status, project.clone_error = "cloning", ""
    db.commit()
    try:
        clone_repository(url, target, secret, runner)
    except CloneFailed as exc:
        shutil.rmtree(target, ignore_errors=True)
        project.clone_status, project.clone_error = "failed", exc.message
        db.commit()
        audit.record("project.clone", actor_user_id=actor, project_id=project_id, target=url, outcome="failure")
        raise
    project.clone_status, project.cloned_at = "cloned", utcnow()
    db.commit()
    audit.record("project.clone", actor_user_id=actor, project_id=project_id, target=url)
    return _view(project)

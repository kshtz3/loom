"""Self-healing CI webhook verification and failure payload normalization."""
from __future__ import annotations

import hashlib
import hmac
import logging
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, Field

from loom_common.errors import ValidationFailed

logger = logging.getLogger(__name__)

MAX_LOG_EXCERPT_CHARS = 4000
_SIGNATURE_PREFIX = "sha256="
_GITHUB_PROVIDERS = frozenset({"github", "github_actions", "github-actions"})
_GITLAB_PROVIDERS = frozenset({"gitlab", "gitlab_ci", "gitlab-ci"})


class RepairMissionSpec(BaseModel):
    """Normalized CI failure specification for a scoped repair mission."""

    provider: str
    repo: str
    branch: str
    commit_sha: str
    failed_jobs: list[str] = Field(default_factory=list)
    log_excerpt: str = ""
    mission_goal: str = ""


def verify_webhook_signature(
    payload_bytes: bytes,
    signature_header: str | None,
    secret: str | None,
) -> bool:
    """Verify an HMAC-SHA256 webhook signature in constant time (fail-closed)."""
    if not secret or not signature_header or not isinstance(payload_bytes, (bytes, bytearray)):
        return False
    supplied = signature_header.strip().lower()
    if not supplied:
        return False
    digest = hmac.new(secret.encode("utf-8"), bytes(payload_bytes), hashlib.sha256).hexdigest()
    expected = f"{_SIGNATURE_PREFIX}{digest}" if supplied.startswith(_SIGNATURE_PREFIX) else digest
    return hmac.compare_digest(supplied, expected)


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _as_str(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _truncate_log(text: str) -> str:
    cleaned = text.strip()
    if len(cleaned) <= MAX_LOG_EXCERPT_CHARS:
        return cleaned
    return cleaned[:MAX_LOG_EXCERPT_CHARS]


def _build_goal(repo: str, branch: str, commit_sha: str, failed_jobs: list[str]) -> str:
    short_sha = commit_sha[:8] if commit_sha else "unknown"
    jobs_label = ", ".join(failed_jobs) if failed_jobs else "CI workflow"
    return f"Repair failing CI ({jobs_label}) on {repo}@{branch} ({short_sha})"


def _extract_github_jobs(payload: Mapping[str, Any], workflow_run: Mapping[str, Any],
                         workflow_job: Mapping[str, Any], check_run: Mapping[str, Any]) -> list[str]:
    jobs: list[str] = []
    explicit = payload.get("failed_jobs")
    if isinstance(explicit, list):
        jobs.extend(_as_str(item) for item in explicit if _as_str(item))
    if workflow_job:
        name = _as_str(workflow_job.get("name"))
        if name and name not in jobs:
            jobs.append(name)
    if check_run:
        name = _as_str(check_run.get("name"))
        if name and name not in jobs:
            jobs.append(name)
    if not jobs and workflow_run:
        name = _as_str(workflow_run.get("name"))
        if name:
            jobs.append(name)
    return jobs


def _parse_github_payload(payload: Mapping[str, Any]) -> RepairMissionSpec:
    repository = _as_dict(payload.get("repository"))
    workflow_run = _as_dict(payload.get("workflow_run"))
    workflow_job = _as_dict(payload.get("workflow_job"))
    check_run = _as_dict(payload.get("check_run"))
    check_suite = _as_dict(check_run.get("check_suite"))

    repo = _as_str(repository.get("full_name")) or _as_str(repository.get("name")) or _as_str(payload.get("repo"))
    if not repo:
        raise ValidationFailed("missing repository name in GitHub CI payload", field="payload")

    branch = (
        _as_str(workflow_run.get("head_branch"))
        or _as_str(workflow_job.get("head_branch"))
        or _as_str(check_suite.get("head_branch"))
        or _as_str(payload.get("branch"))
    )
    commit_sha = (
        _as_str(workflow_run.get("head_sha"))
        or _as_str(workflow_job.get("head_sha"))
        or _as_str(check_run.get("head_sha"))
        or _as_str(payload.get("commit_sha"))
    )
    failed_jobs = _extract_github_jobs(payload, workflow_run, workflow_job, check_run)
    output = _as_dict(check_run.get("output"))
    raw_log = (
        _as_str(payload.get("log_excerpt"))
        or _as_str(output.get("text"))
        or _as_str(output.get("summary"))
        or _as_str(workflow_run.get("conclusion"))
    )
    return RepairMissionSpec(
        provider="github",
        repo=repo,
        branch=branch,
        commit_sha=commit_sha,
        failed_jobs=failed_jobs,
        log_excerpt=_truncate_log(raw_log),
        mission_goal=_build_goal(repo, branch, commit_sha, failed_jobs),
    )


def _extract_gitlab_jobs(payload: Mapping[str, Any]) -> list[str]:
    jobs: list[str] = []
    builds = payload.get("builds")
    if isinstance(builds, list):
        for item in builds:
            entry = _as_dict(item)
            if _as_str(entry.get("status")).lower() == "failed" and _as_str(entry.get("name")):
                jobs.append(_as_str(entry.get("name")))
    build_name = _as_str(payload.get("build_name"))
    if build_name and _as_str(payload.get("build_status")).lower() == "failed" and build_name not in jobs:
        jobs.append(build_name)
    return jobs


def _parse_gitlab_payload(payload: Mapping[str, Any]) -> RepairMissionSpec:
    project = _as_dict(payload.get("project"))
    repository = _as_dict(payload.get("repository"))
    attrs = _as_dict(payload.get("object_attributes"))

    repo = (
        _as_str(project.get("path_with_namespace"))
        or _as_str(project.get("name"))
        or _as_str(payload.get("project_name"))
        or _as_str(repository.get("name"))
    )
    if not repo:
        raise ValidationFailed("missing project name in GitLab CI payload", field="payload")

    branch = _as_str(attrs.get("ref")) or _as_str(payload.get("ref")) or _as_str(payload.get("branch"))
    commit_sha = _as_str(attrs.get("sha")) or _as_str(payload.get("sha")) or _as_str(payload.get("commit_sha"))
    failed_jobs = _extract_gitlab_jobs(payload)
    raw_log = (
        _as_str(payload.get("log_excerpt"))
        or _as_str(payload.get("build_failure_reason"))
        or _as_str(attrs.get("detailed_status"))
    )
    return RepairMissionSpec(
        provider="gitlab",
        repo=repo,
        branch=branch,
        commit_sha=commit_sha,
        failed_jobs=failed_jobs,
        log_excerpt=_truncate_log(raw_log),
        mission_goal=_build_goal(repo, branch, commit_sha, failed_jobs),
    )


def parse_ci_failure_payload(provider: str, payload: Mapping[str, Any]) -> RepairMissionSpec:
    """Normalize a GitHub Actions or GitLab CI failure payload into a RepairMissionSpec."""
    if not isinstance(payload, Mapping):
        raise ValidationFailed("CI payload must be a JSON object", field="payload")
    normalized = provider.strip().lower()
    if normalized in _GITHUB_PROVIDERS:
        return _parse_github_payload(payload)
    if normalized in _GITLAB_PROVIDERS:
        return _parse_gitlab_payload(payload)
    raise ValidationFailed(f"unsupported CI provider: {provider}", field="provider")

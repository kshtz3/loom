"""Unit and route tests for self-healing CI webhook verification and payload parsing."""
from __future__ import annotations

import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from config import settings
from loom_common.errors import ValidationFailed
from main import app
from orchestrator.ci_healer import (
    MAX_LOG_EXCERPT_CHARS,
    parse_ci_failure_payload,
    verify_webhook_signature,
)

FAKE_WEBHOOK_SECRET = "test-webhook-secret-not-real-0000"
OPERATOR_HEADERS = {"x-loom-token": settings.api_token}


def _sign(body: bytes, secret: str, prefix: str = "sha256=") -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"{prefix}{digest}"


def test_verify_webhook_signature_accepts_valid_prefixed_and_raw() -> None:
    payload = b'{"event":"workflow_run"}'
    prefixed = _sign(payload, FAKE_WEBHOOK_SECRET)
    raw = _sign(payload, FAKE_WEBHOOK_SECRET, prefix="")
    assert verify_webhook_signature(payload, prefixed, FAKE_WEBHOOK_SECRET) is True
    assert verify_webhook_signature(payload, prefixed.upper(), FAKE_WEBHOOK_SECRET) is True
    assert verify_webhook_signature(payload, raw, FAKE_WEBHOOK_SECRET) is True


def test_verify_webhook_signature_fails_closed() -> None:
    payload = b'{"event":"workflow_run"}'
    valid = _sign(payload, FAKE_WEBHOOK_SECRET)
    assert verify_webhook_signature(payload, None, FAKE_WEBHOOK_SECRET) is False
    assert verify_webhook_signature(payload, "", FAKE_WEBHOOK_SECRET) is False
    assert verify_webhook_signature(payload, "   ", FAKE_WEBHOOK_SECRET) is False
    assert verify_webhook_signature(payload, valid, None) is False
    assert verify_webhook_signature(payload, valid, "") is False
    assert verify_webhook_signature(b'{"tampered":true}', valid, FAKE_WEBHOOK_SECRET) is False
    assert verify_webhook_signature(payload, "sha256=deadbeef", FAKE_WEBHOOK_SECRET) is False


def test_parse_github_workflow_run_payload() -> None:
    payload = {
        "repository": {"full_name": "acme/loom"},
        "workflow_run": {
            "name": "CI",
            "head_branch": "main",
            "head_sha": "abc12345def67890",
            "conclusion": "failure",
        },
        "failed_jobs": ["unit-tests", "lint"],
        "log_excerpt": "AssertionError: expected 200 got 500",
    }
    spec = parse_ci_failure_payload("github", payload)
    assert spec.provider == "github"
    assert spec.repo == "acme/loom"
    assert spec.branch == "main"
    assert spec.commit_sha == "abc12345def67890"
    assert spec.failed_jobs == ["unit-tests", "lint"]
    assert spec.log_excerpt == "AssertionError: expected 200 got 500"
    assert "acme/loom@main" in spec.mission_goal


def test_parse_github_check_run_payload_and_truncation() -> None:
    long_log = "x" * (MAX_LOG_EXCERPT_CHARS + 250)
    payload = {
        "repository": {"full_name": "acme/loom"},
        "check_run": {
            "name": "pytest",
            "head_sha": "11223344",
            "check_suite": {"head_branch": "feat/ci-heal"},
            "output": {"text": long_log},
        },
    }
    spec = parse_ci_failure_payload("github_actions", payload)
    assert spec.repo == "acme/loom"
    assert spec.branch == "feat/ci-heal"
    assert spec.commit_sha == "11223344"
    assert spec.failed_jobs == ["pytest"]
    assert len(spec.log_excerpt) == MAX_LOG_EXCERPT_CHARS


def test_parse_gitlab_pipeline_payload() -> None:
    payload = {
        "object_kind": "pipeline",
        "project": {"path_with_namespace": "acme/loom"},
        "object_attributes": {"ref": "develop", "sha": "99887766", "detailed_status": "failed"},
        "builds": [
            {"name": "lint", "status": "success"},
            {"name": "pytest", "status": "failed"},
            {"name": "build", "status": "failed"},
        ],
        "log_excerpt": "FAILED tests/test_api.py::test_health",
    }
    spec = parse_ci_failure_payload("gitlab", payload)
    assert spec.provider == "gitlab"
    assert spec.repo == "acme/loom"
    assert spec.branch == "develop"
    assert spec.commit_sha == "99887766"
    assert spec.failed_jobs == ["pytest", "build"]
    assert spec.log_excerpt == "FAILED tests/test_api.py::test_health"


def test_parse_gitlab_build_payload() -> None:
    payload = {
        "object_kind": "build",
        "project_name": "acme/loom",
        "ref": "main",
        "sha": "deadbeef1234",
        "build_name": "integration",
        "build_status": "failed",
        "build_failure_reason": "script_failure",
    }
    spec = parse_ci_failure_payload("gitlab_ci", payload)
    assert spec.provider == "gitlab"
    assert spec.repo == "acme/loom"
    assert spec.failed_jobs == ["integration"]
    assert spec.log_excerpt == "script_failure"


def test_parse_ci_failure_payload_rejects_invalid_inputs() -> None:
    with pytest.raises(ValidationFailed):
        parse_ci_failure_payload("jenkins", {"repository": {"full_name": "acme/loom"}})
    with pytest.raises(ValidationFailed):
        parse_ci_failure_payload("github", {"workflow_run": {"head_branch": "main"}})
    with pytest.raises(ValidationFailed):
        parse_ci_failure_payload("gitlab", {"object_attributes": {"ref": "main"}})


def test_webhook_ci_route_accepts_valid_github_and_gitlab(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "signing_key", FAKE_WEBHOOK_SECRET)
    client = TestClient(app, headers=OPERATOR_HEADERS)

    gh_body = json.dumps({
        "repository": {"full_name": "acme/loom"},
        "workflow_run": {"name": "Tests", "head_branch": "main", "head_sha": "abcdef12"},
        "log_excerpt": "1 failed in 2.1s",
    }).encode("utf-8")
    gh_res = client.post(
        "/api/webhooks/ci",
        content=gh_body,
        headers={
            "content-type": "application/json",
            "x-github-event": "workflow_run",
            "x-hub-signature-256": _sign(gh_body, FAKE_WEBHOOK_SECRET),
        },
    )
    assert gh_res.status_code == 200
    gh_data = gh_res.json()
    assert gh_data["accepted"] is True
    assert gh_data["mission_spec"]["provider"] == "github"
    assert gh_data["mission_spec"]["repo"] == "acme/loom"
    assert gh_data["mission_spec"]["failed_jobs"] == ["Tests"]

    gl_body = json.dumps({
        "object_kind": "pipeline",
        "project": {"path_with_namespace": "acme/loom"},
        "object_attributes": {"ref": "main", "sha": "fedcba98"},
        "builds": [{"name": "ruff", "status": "failed"}],
    }).encode("utf-8")
    gl_res = client.post(
        "/api/webhooks/ci",
        content=gl_body,
        headers={
            "content-type": "application/json",
            "x-gitlab-event": "Pipeline Hook",
            "x-loom-signature": _sign(gl_body, FAKE_WEBHOOK_SECRET),
        },
    )
    assert gl_res.status_code == 200
    gl_data = gl_res.json()
    assert gl_data["accepted"] is True
    assert gl_data["mission_spec"]["provider"] == "gitlab"
    assert gl_data["mission_spec"]["failed_jobs"] == ["ruff"]


def test_webhook_ci_route_rejects_bad_signature_and_bad_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "signing_key", FAKE_WEBHOOK_SECRET)
    client = TestClient(app, headers=OPERATOR_HEADERS)

    body = b'{"repository":{"full_name":"acme/loom"}}'
    missing_sig = client.post("/api/webhooks/ci", content=body, headers={"content-type": "application/json"})
    assert missing_sig.status_code == 401

    bad_sig = client.post(
        "/api/webhooks/ci",
        content=body,
        headers={"content-type": "application/json", "x-hub-signature-256": "sha256=invalid"},
    )
    assert bad_sig.status_code == 401

    bad_json = b"{not-json"
    bad_json_res = client.post(
        "/api/webhooks/ci",
        content=bad_json,
        headers={
            "content-type": "application/json",
            "x-hub-signature-256": _sign(bad_json, FAKE_WEBHOOK_SECRET),
        },
    )
    assert bad_json_res.status_code == 422

    monkeypatch.setattr(settings, "signing_key", "")
    no_secret_res = client.post(
        "/api/webhooks/ci",
        content=body,
        headers={
            "content-type": "application/json",
            "x-hub-signature-256": _sign(body, FAKE_WEBHOOK_SECRET),
        },
    )
    assert no_secret_res.status_code == 401

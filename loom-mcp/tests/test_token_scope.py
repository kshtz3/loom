"""Unit tests for token-derived identity verification and project scope enforcement."""
import time
from dataclasses import FrozenInstanceError
from typing import Any

import jwt
import pytest
import redis

from lib.auth import CallerIdentity, revoked_jti_key, verify_caller_token
from lib.errors import AuthenticationError, CrossProjectAccessError
from lib.scope import resolve_scoped_args
from lib.spec import ToolSpec
from registry import dispatch_tool, register_tool

TEST_SIGNING_KEY = "test-signing-key-not-a-real-secret-0123456789"


class _FakeValkey:
    """In-memory Valkey stub supporting revocation key lookups."""

    def __init__(self, revoked: set[str] | None = None, fail: bool = False) -> None:
        self._revoked = set(revoked or ())
        self._fail = fail
        self.checked_keys: list[str] = []

    def exists(self, key: str) -> int:
        self.checked_keys.append(key)
        if self._fail:
            raise redis.ConnectionError("valkey unavailable")
        return 1 if key in self._revoked else 0


def _make_token(
    *,
    agent_id: str = "agent-1",
    project_id: str = "proj-1",
    attempt_id: str = "attempt-1",
    tool_groups: list[str] | None = None,
    jti: str = "jti-abc-123",
    purpose: str = "agent-session",
    exp_offset: int = 300,
    iat_offset: int = 0,
    signing_key: str = TEST_SIGNING_KEY,
    omit: tuple[str, ...] = (),
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "agent_id": agent_id,
        "project_id": project_id,
        "attempt_id": attempt_id,
        "tool_groups": ["tasks", "git"] if tool_groups is None else tool_groups,
        "jti": jti,
        "iat": now + iat_offset,
        "exp": now + exp_offset,
        "purpose": purpose,
    }
    for key in omit:
        payload.pop(key, None)
    return jwt.encode(payload, signing_key, algorithm="HS256")


def test_valid_token_resolves_immutable_caller_identity() -> None:
    """A valid HS256 Session_Token resolves an immutable CallerIdentity and checks Valkey."""
    valkey = _FakeValkey()
    token = _make_token(tool_groups=["tasks", "tasks", "board"])

    identity = verify_caller_token(token, signing_key=TEST_SIGNING_KEY, valkey_client=valkey)

    assert isinstance(identity, CallerIdentity)
    assert identity.agent_id == "agent-1"
    assert identity.project_id == "proj-1"
    assert identity.attempt_id == "attempt-1"
    assert identity.tool_groups == ("tasks", "board")
    assert identity.jti == "jti-abc-123"
    assert valkey.checked_keys == [revoked_jti_key("jti-abc-123")]

    with pytest.raises(FrozenInstanceError):
        identity.agent_id = "spoofed"  # type: ignore[misc]


def test_revoked_jti_is_rejected() -> None:
    """A token whose jti is present in Valkey revocation store is rejected."""
    valkey = _FakeValkey(revoked={revoked_jti_key("jti-revoked")})
    token = _make_token(jti="jti-revoked")

    with pytest.raises(AuthenticationError) as exc_info:
        verify_caller_token(token, signing_key=TEST_SIGNING_KEY, valkey_client=valkey)
    assert exc_info.value.code == "unauthorized"
    assert "revoked" in exc_info.value.message


def test_valkey_error_or_missing_client_fails_closed() -> None:
    """Valkey unavailability fails closed with retryable AuthenticationError."""
    token = _make_token()
    with pytest.raises(AuthenticationError) as exc_err:
        verify_caller_token(token, signing_key=TEST_SIGNING_KEY, valkey_client=_FakeValkey(fail=True))
    assert exc_err.value.retryable is True

    with pytest.raises(AuthenticationError) as exc_none:
        verify_caller_token(token, signing_key=TEST_SIGNING_KEY, valkey_client=None)
    assert exc_none.value.retryable is True


def test_expired_tampered_or_invalid_claims_token_is_rejected() -> None:
    """Expired, tampered, wrong-purpose, or incomplete tokens are rejected."""
    valkey = _FakeValkey()
    bad_tokens = [
        None,
        "",
        "not-a-jwt",
        _make_token(exp_offset=-10),
        _make_token(iat_offset=120),
        _make_token(signing_key="wrong-signing-key-0123456789"),
        _make_token(purpose="operator-session"),
        _make_token(omit=("project_id",)),
        _make_token(omit=("jti",)),
        _make_token(agent_id="   "),
    ]
    for bad in bad_tokens:
        with pytest.raises(AuthenticationError):
            verify_caller_token(bad, signing_key=TEST_SIGNING_KEY, valkey_client=valkey)


def test_spoofed_agent_and_attempt_id_are_overwritten_by_token_identity() -> None:
    """Spoofed agent_id and attempt_id in arguments are overwritten by token-derived identity."""
    identity = CallerIdentity(
        agent_id="real-agent",
        project_id="proj-1",
        attempt_id="real-attempt",
        tool_groups=("tasks",),
        jti="jti-1",
    )
    scoped = resolve_scoped_args(
        identity,
        {
            "agent_id": "spoofed-agent",
            "attempt_id": "spoofed-attempt",
            "project_id": "proj-1",
            "task_id": "task-9",
        },
    )
    assert scoped["agent_id"] == "real-agent"
    assert scoped["attempt_id"] == "real-attempt"
    assert scoped["project_id"] == "proj-1"
    assert scoped["task_id"] == "task-9"


@pytest.mark.parametrize("field_name", ["project_id", "target_project_id", "resource_project_id"])
def test_cross_project_arguments_raise_structured_error(field_name: str) -> None:
    """Any project reference differing from identity.project_id raises CrossProjectAccessError."""
    identity = CallerIdentity(
        agent_id="agent-1",
        project_id="proj-1",
        attempt_id="attempt-1",
        tool_groups=("tasks",),
        jti="jti-1",
    )
    with pytest.raises(CrossProjectAccessError) as exc_info:
        resolve_scoped_args(identity, {field_name: "proj-other"})

    err = exc_info.value
    assert err.code == "cross_project_forbidden"
    assert err.field == field_name
    assert err.retryable is False
    assert err.status_code == 403


def test_dispatch_tool_with_token_enforces_identity_and_project_scope() -> None:
    """dispatch_tool verifies token, overwrites spoofed identity, and rejects cross-project calls."""
    local_registry: dict[str, ToolSpec] = {}
    register_tool(
        ToolSpec(
            name="scoped_action",
            group="tasks",
            description="Test tool that receives token-derived identity and project scope.",
            input_schema={
                "type": "object",
                "properties": {
                    "agent_id": {"type": "string"},
                    "attempt_id": {"type": "string"},
                    "project_id": {"type": "string"},
                },
                "required": ["project_id"],
            },
            risk_class="low",
            handler=lambda agent_id, attempt_id, project_id: {
                "agent_id": agent_id,
                "attempt_id": attempt_id,
                "project_id": project_id,
            },
        ),
        local_registry,
    )

    valkey = _FakeValkey()
    token = _make_token(agent_id="token-agent", attempt_id="token-attempt", project_id="proj-1")

    ok = dispatch_tool(
        "scoped_action",
        {"agent_id": "evil-agent", "attempt_id": "evil-attempt", "project_id": "proj-1"},
        registry=local_registry,
        token=token,
        signing_key=TEST_SIGNING_KEY,
        valkey_client=valkey,
    )
    assert ok == {
        "data": {
            "agent_id": "token-agent",
            "attempt_id": "token-attempt",
            "project_id": "proj-1",
        },
        "error": None,
    }

    cross_project = dispatch_tool(
        "scoped_action",
        {"project_id": "proj-2"},
        registry=local_registry,
        token=token,
        signing_key=TEST_SIGNING_KEY,
        valkey_client=valkey,
    )
    assert cross_project["data"] is None
    assert cross_project["error"]["code"] == "cross_project_forbidden"
    assert cross_project["error"]["field"] == "project_id"
    assert cross_project["error"]["retryable"] is False

    revoked_valkey = _FakeValkey(revoked={revoked_jti_key("jti-abc-123")})
    revoked_reply = dispatch_tool(
        "scoped_action",
        {"project_id": "proj-1"},
        registry=local_registry,
        token=token,
        signing_key=TEST_SIGNING_KEY,
        valkey_client=revoked_valkey,
    )
    assert revoked_reply["data"] is None
    assert revoked_reply["error"]["code"] == "unauthorized"

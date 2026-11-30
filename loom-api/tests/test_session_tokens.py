"""Unit tests for scoped Session_Token issuance, sub-agent narrowing, and Valkey revocation."""
from datetime import timedelta
from unittest.mock import MagicMock

import jwt
import pytest
import redis

from lib.exceptions import AuthenticationError, AuthorizationError, ValidationFailed
from lib.leases import default_store
from lib.timeutil import utcnow
from rbac import session_tokens


def _valkey() -> redis.Redis:
    return default_store().client


def test_issue_and_verify_round_trip() -> None:
    now = utcnow()
    client = _valkey()
    token1 = session_tokens.issue_session_token(
        agent_id="ag_1",
        project_id="proj_1",
        attempt_id="att_1",
        tool_groups=["files", "git", "files"],
        attempt_timeout_seconds=600,
        now=now,
        client=client,
    )
    token2 = session_tokens.issue_session_token(
        agent_id="ag_1",
        project_id="proj_1",
        attempt_id="att_1",
        tool_groups=["files"],
        attempt_timeout_seconds=600,
        now=now,
        client=client,
    )

    claims = session_tokens.verify_session_token(token1, now=now, client=client)
    claims2 = session_tokens.verify_session_token(token2, now=now, client=client)
    assert claims.agent_id == "ag_1"
    assert claims.project_id == "proj_1"
    assert claims.attempt_id == "att_1"
    assert claims.tool_groups == ("files", "git")
    assert claims.iat == int(now.timestamp())
    assert claims.exp == int(now.timestamp()) + 600
    assert claims.jti and claims.jti != claims2.jti

    client.delete(session_tokens.attempt_jtis_key("att_1"))


def test_exp_capped_by_attempt_timeout() -> None:
    now = utcnow()
    client = _valkey()

    capped = session_tokens.issue_session_token(
        agent_id="ag_cap",
        project_id="proj_cap",
        attempt_id="att_cap",
        tool_groups=["tasks"],
        attempt_timeout_seconds=300,
        ttl_seconds=900,
        now=now,
    )
    claims_capped = session_tokens.verify_session_token(capped, now=now, client=client)
    assert claims_capped.exp == int(now.timestamp()) + 300

    shorter = session_tokens.issue_session_token(
        agent_id="ag_cap",
        project_id="proj_cap",
        attempt_id="att_cap",
        tool_groups=["tasks"],
        attempt_timeout_seconds=300,
        ttl_seconds=120,
        now=now,
    )
    claims_shorter = session_tokens.verify_session_token(shorter, now=now, client=client)
    assert claims_shorter.exp == int(now.timestamp()) + 120

    with pytest.raises(ValidationFailed):
        session_tokens.issue_session_token(
            agent_id="",
            project_id="proj_cap",
            attempt_id="att_cap",
            tool_groups=["tasks"],
            attempt_timeout_seconds=300,
        )
    with pytest.raises(ValidationFailed):
        session_tokens.issue_session_token(
            agent_id="ag_cap",
            project_id="proj_cap",
            attempt_id="att_cap",
            tool_groups=["tasks"],
            attempt_timeout_seconds=0,
        )


def test_sub_agent_token_scope_subset_and_escalation_rejection() -> None:
    now = utcnow()
    client = _valkey()
    parent_token = session_tokens.issue_session_token(
        agent_id="ag_parent",
        project_id="proj_sub",
        attempt_id="att_sub",
        tool_groups=["files", "git", "tests"],
        attempt_timeout_seconds=600,
        now=now,
        client=client,
    )
    parent_claims = session_tokens.verify_session_token(parent_token, now=now, client=client)

    sub_token = session_tokens.issue_sub_agent_token(
        parent_token,
        sub_agent_id="ag_child",
        tool_groups=["files", "tests"],
        ttl_seconds=300,
        now=now + timedelta(seconds=60),
        client=client,
    )
    sub_claims = session_tokens.verify_session_token(
        sub_token,
        now=now + timedelta(seconds=60),
        client=client,
    )
    assert sub_claims.agent_id == "ag_child"
    assert sub_claims.project_id == "proj_sub"
    assert sub_claims.attempt_id == "att_sub"
    assert sub_claims.tool_groups == ("files", "tests")
    assert sub_claims.jti != parent_claims.jti
    assert sub_claims.exp <= parent_claims.exp

    with pytest.raises(AuthorizationError):
        session_tokens.issue_sub_agent_token(
            parent_token,
            sub_agent_id="ag_child",
            tool_groups=["files", "terminal"],
            now=now,
            client=client,
        )

    with pytest.raises(AuthorizationError):
        session_tokens.issue_sub_agent_token(
            parent_token,
            sub_agent_id="ag_child",
            tool_groups=["files"],
            ttl_seconds=600,
            now=now + timedelta(seconds=60),
            client=client,
        )

    client.delete(session_tokens.attempt_jtis_key("att_sub"))


def test_jti_revocation_and_attempt_revocation() -> None:
    now = utcnow()
    client = _valkey()
    token = session_tokens.issue_session_token(
        agent_id="ag_rev",
        project_id="proj_rev",
        attempt_id="att_rev",
        tool_groups=["files"],
        attempt_timeout_seconds=600,
        now=now,
        client=client,
    )
    claims = session_tokens.verify_session_token(token, now=now, client=client)

    jti = session_tokens.revoke_token(token, now=now, client=client)
    assert jti == claims.jti
    ttl = client.ttl(session_tokens.revoked_key(jti))
    assert 0 < ttl <= 600

    with pytest.raises(AuthenticationError):
        session_tokens.verify_session_token(token, now=now, client=client)

    with pytest.raises(AuthenticationError):
        session_tokens.issue_sub_agent_token(
            token,
            sub_agent_id="ag_child",
            tool_groups=["files"],
            now=now,
            client=client,
        )

    token_a = session_tokens.issue_session_token(
        agent_id="ag_1",
        project_id="proj_rev",
        attempt_id="att_rev_all",
        tool_groups=["files"],
        attempt_timeout_seconds=600,
        now=now,
        client=client,
    )
    token_b = session_tokens.issue_session_token(
        agent_id="ag_2",
        project_id="proj_rev",
        attempt_id="att_rev_all",
        tool_groups=["git"],
        attempt_timeout_seconds=600,
        now=now,
        client=client,
    )
    revoked_count = session_tokens.revoke_attempt("att_rev_all", ttl_seconds=300, client=client)
    assert revoked_count == 2
    with pytest.raises(AuthenticationError):
        session_tokens.verify_session_token(token_a, now=now, client=client)
    with pytest.raises(AuthenticationError):
        session_tokens.verify_session_token(token_b, now=now, client=client)

    client.delete(session_tokens.revoked_key(jti))


def test_verification_fails_closed_on_tamper_expiry_or_valkey_outage() -> None:
    now = utcnow()
    client = _valkey()
    token = session_tokens.issue_session_token(
        agent_id="ag_sec",
        project_id="proj_sec",
        attempt_id="att_sec",
        tool_groups=["files"],
        attempt_timeout_seconds=60,
        now=now,
    )

    tampered = token[:-2] + ("AA" if token[-2:] != "AA" else "BB")
    with pytest.raises(AuthenticationError):
        session_tokens.verify_session_token(tampered, now=now, client=client)

    with pytest.raises(AuthenticationError):
        session_tokens.verify_session_token(None, now=now, client=client)

    with pytest.raises(AuthenticationError):
        session_tokens.verify_session_token(token, now=now + timedelta(seconds=120), client=client)

    missing_claim_token = jwt.encode(
        {
            "agent_id": "ag_sec",
            "project_id": "proj_sec",
            "attempt_id": "att_sec",
            "tool_groups": ["files"],
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=60)).timestamp()),
            "purpose": session_tokens.TOKEN_PURPOSE,
        },
        session_tokens._secret(),
        algorithm=session_tokens.ALGORITHM,
    )
    with pytest.raises(AuthenticationError):
        session_tokens.verify_session_token(missing_claim_token, now=now, client=client)

    broken_valkey = MagicMock(spec=redis.Redis)
    broken_valkey.exists.side_effect = redis.ConnectionError("valkey down")
    with pytest.raises(AuthenticationError) as exc_info:
        session_tokens.verify_session_token(token, now=now, client=broken_valkey)
    assert exc_info.value.retryable is True

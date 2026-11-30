"""Interim per-Attempt session token for a sandboxed loom-agent (task 7.8).

Design note. Task 8.2 introduces scoped Session_Tokens issued and checked by the MCP session
service, with the Agent_Role tool set and credential segregation. Until it lands, the dispatcher
needs something to put in `LOOM_SESSION_TOKEN`, and it must not be the operator token, the runner
token or the gateway token. This module issues a signed token with the narrowest scope that
describes an Attempt: it names one Attempt, one Task, one Project and one agent, grants only the
`attempt:report` scope and expires with the Attempt timeout. It carries no provider key and no
operator privilege, and loom-api accepts it for no route. loom-mcp and loom-gateway do not read it
yet, so a sandbox started today authenticates only after 8.2 swaps `issue` for the session
service. Callers use `issue` and `verify` and nothing else, so that swap touches this file only.
"""
import hashlib
import secrets
from datetime import datetime, timedelta

import jwt

from config import settings
from lib.timeutil import utcnow

ALGORITHM = "HS256"
PURPOSE = "attempt-session"
SCOPE = "attempt:report"
REQUIRED_CLAIMS = ["exp", "sub", "pid", "tid", "aid", "scope", "purpose"]


def _secret() -> str:
    """Signing secret, domain separated from the user session secret and derived from server-side values only."""
    base = settings.signing_key or settings.api_token
    return hashlib.sha256(f"loom-attempt-session|{base}".encode()).hexdigest()


def issue(*, project_id: str, task_id: str, attempt_id: str, agent_id: str, ttl_seconds: int,
          now: datetime | None = None) -> str:
    """Sign a token for one Attempt. It expires `ttl_seconds` after `now`."""
    moment = now or utcnow()
    claims = {"sub": attempt_id, "pid": project_id, "tid": task_id, "aid": agent_id, "scope": SCOPE,
              "purpose": PURPOSE, "jti": secrets.token_hex(8), "iat": int(moment.timestamp()),
              "exp": int((moment + timedelta(seconds=max(60, ttl_seconds))).timestamp())}
    return jwt.encode(claims, _secret(), algorithm=ALGORITHM)


def verify(token: str | None) -> dict | None:
    """The claims of a valid, unexpired attempt token, or None."""
    if not token:
        return None
    try:
        claims = jwt.decode(token, _secret(), algorithms=[ALGORITHM], options={"require": REQUIRED_CLAIMS})
    except jwt.PyJWTError:
        return None
    return claims if claims.get("purpose") == PURPOSE and claims.get("scope") == SCOPE else None

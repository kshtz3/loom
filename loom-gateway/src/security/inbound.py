"""Inbound authentication for the gateway: the service token or a signed agent Session_Token, else 401."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from loom_common.errors import AuthenticationError, exception_to_response

from config import Settings

PUBLIC_PATHS = frozenset({"/health"})
SESSION_PURPOSE = "agent-session"
REQUIRED_CLAIMS = ("agent_id", "project_id", "jti", "exp")
BEARER_PREFIX = "bearer "

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]


def session_secret(signing_base: str) -> str:
    """Domain-separated HS256 secret, derived the same way loom-api derives it for Session_Tokens."""
    return hashlib.sha256(f"loom-agent-session|{signing_base}".encode()).hexdigest()


def _b64decode(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def verify_session_jwt(token: str, signing_base: str, *, now: float | None = None) -> dict[str, Any] | None:
    """Return the claims of a valid, unexpired agent Session_Token, or None for anything else."""
    if not signing_base:
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        header = json.loads(_b64decode(parts[0]))
        claims = json.loads(_b64decode(parts[1]))
        given = _b64decode(parts[2])
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(header, dict) or header.get("alg") != "HS256" or not isinstance(claims, dict):
        return None
    wanted = hmac.new(session_secret(signing_base).encode(), f"{parts[0]}.{parts[1]}".encode("ascii"),
                      hashlib.sha256).digest()
    if not hmac.compare_digest(given, wanted):
        return None
    exp = claims.get("exp")
    current = time.time() if now is None else now
    if claims.get("purpose") != SESSION_PURPOSE or any(k not in claims for k in REQUIRED_CLAIMS):
        return None
    if not isinstance(exp, (int, float)) or current >= float(exp):
        return None
    return claims


def is_authenticated(authorization: str, service_token: str, signing_base: str) -> bool:
    """True when `authorization` carries the service token or a valid Session_Token."""
    if not authorization.lower().startswith(BEARER_PREFIX):
        return False
    presented = authorization[len(BEARER_PREFIX):].strip()
    if not presented:
        return False
    if service_token and hmac.compare_digest(presented.encode(), service_token.encode()):
        return True
    return verify_session_jwt(presented, signing_base) is not None


class InboundAuthMiddleware:
    """Pure ASGI middleware so streaming responses pass through untouched."""

    def __init__(self, app: Callable[[Scope, Receive, Send], Awaitable[None]], settings: Settings) -> None:
        self._app = app
        self._settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in PUBLIC_PATHS or scope["method"] == "OPTIONS":
            await self._app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        if is_authenticated(headers.get("authorization", ""), self._settings.gateway_token,
                            self._settings.signing_key):
            await self._app(scope, receive, send)
            return
        status, envelope = exception_to_response(AuthenticationError("Authentication required"))
        body = json.dumps(envelope).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

"""Central authentication and authorization for every /api/ request.

Handlers never check roles themselves. A request is allowed only when it carries a valid
session token (or the runner token on /api/runner/) and the caller's role meets the policy.
Authorization failures are written to the Audit_Log.
"""
import logging
from dataclasses import dataclass

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from sqlalchemy.orm import Session
from starlette.responses import Response

from config import settings
from lib.auth import GATEWAY_HEADER, OPERATOR_HEADER, RUNNER_HEADER, token_ok
from lib.db import session_scope
from loom_common.errors import error_envelope
from rbac import accounts, policy, sessions
from rbac.sessions import Principal
from services import audit

logger = logging.getLogger("loom.rbac")
SERVICE_PRINCIPAL = Principal(user_id="service:api-token", role="admin", service=True)
GATEWAY_PRINCIPAL = Principal(user_id="service:gateway", role="viewer", service=True)
DENIED_ACTION = "authz.denied"


@dataclass(frozen=True)
class Verdict:
    """Result of checking one request: allowed, unauthenticated or forbidden."""

    status: int
    principal: Principal | None = None
    project_id: str | None = None
    required: str = ""


def bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    return value.strip() if scheme.lower() == "bearer" and value.strip() else None


def _service_principal(supplied: str | None) -> Principal | None:
    """The API token still authenticates internal services such as loom-mcp, never the console."""
    return SERVICE_PRINCIPAL if token_ok(supplied, settings.api_token) else None


def _principal(db: Session, token: str | None, stream_token: str | None, path: str) -> Principal | None:
    """Resolve a bearer token. The stream cookie is honoured on the event stream path only."""
    principal = sessions.resolve(db, token)
    if principal is None and path == policy.STREAM_PATH:
        principal = sessions.resolve_stream(db, stream_token)
    return principal


def _target_projects(db: Session, path: str, query_project: str | None, body_project: str | None) -> list[str]:
    """Every project a request touches: from the path, the query, the body or the record it addresses."""
    found = [policy.project_id_from(path, query_project), body_project]
    record = policy.owned_record_from(path)
    if record is not None:
        found.append(accounts.project_of_record(db, *record))
    return list(dict.fromkeys(item for item in found if item))


def _check_projects(db: Session, principal: Principal, projects: list[str], required: str) -> Verdict:
    if not projects and not policy.is_allowed(principal.role, None, None, required):
        return Verdict(403, principal, None, required)
    for project_id in projects:
        member = accounts.membership_role(db, principal.user_id, project_id)
        if not policy.is_allowed(principal.role, member, project_id, required):
            return Verdict(403, principal, project_id, required)
    return Verdict(200, principal, projects[0] if projects else None, required)


def authorize(token: str | None, service_token: str | None, method: str, path: str,
              query_project: str | None, body_project: str | None = None,
              stream_token: str | None = None) -> Verdict:
    """Synchronous decision for one request. Runs in a worker thread.

    A request is allowed only when the caller's role covers every project it touches.
    """
    required = policy.required_role(method, path)
    principal = _service_principal(service_token)
    if principal is not None:
        return Verdict(200, principal, policy.project_id_from(path, query_project), required)
    with session_scope() as db:
        principal = _principal(db, token, stream_token, path)
        if principal is None:
            return Verdict(401)
        projects = _target_projects(db, path, query_project, body_project)
        return _check_projects(db, principal, projects, required)


def session_principal(token: str | None) -> Principal | None:
    """The caller behind a live session token, or None. Used by the websocket handshake."""
    with session_scope() as db:
        return sessions.resolve(db, token)


def session_valid(token: str | None) -> bool:
    """True when `token` is a live session token."""
    return session_principal(token) is not None


def _deny(request: Request, verdict: Verdict) -> JSONResponse:
    if verdict.status == 401:
        return JSONResponse(error_envelope("unauthorized", "missing, invalid or expired session"), status_code=401)
    principal = verdict.principal
    audit.record(DENIED_ACTION, actor_user_id=principal.user_id if principal else None,
                 project_id=verdict.project_id, target=f"{request.method} {request.url.path}",
                 outcome="denied")
    message = f"role {verdict.required} is required for this action"
    return JSONResponse(error_envelope("forbidden", message), status_code=403)


async def _body_project(request: Request) -> str | None:
    """The project named in a JSON write body, so membership covers ids given only there."""
    if request.method in policy.SAFE_METHODS:
        return None
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > policy.MAX_BODY_SCAN_BYTES:
        return None
    return policy.body_project_id(await request.body(), request.headers.get("content-type", ""))


def gateway_verdict(supplied: str | None, method: str, path: str) -> int | None:
    """Decide a request that belongs to the gateway service token.

    200: the token is valid and the route is on the gateway allowlist. 401: the route is gateway-only (or the
    token header was sent) and the token is wrong. None: not a gateway request, use the normal checks.
    """
    internal = path.startswith(policy.GATEWAY_ONLY_PREFIX)
    if supplied is None and not internal:
        return None
    valid = bool(settings.gateway_token) and token_ok(supplied, settings.gateway_token)
    return 200 if valid and policy.is_gateway_route(method, path) else 401


class RbacMiddleware(BaseHTTPMiddleware):
    """Protects /api/*. Static console files, /health and /ws (self-authenticating) are public."""

    @staticmethod
    def _gateway(request: Request, path: str) -> JSONResponse | bool | None:
        """None: not a gateway request. True: authenticated gateway call. A response: rejected."""
        status = gateway_verdict(request.headers.get(GATEWAY_HEADER), request.method, path)
        if status is None:
            return None
        if status == 200:
            request.state.principal = GATEWAY_PRINCIPAL
            request.state.user_id = GATEWAY_PRINCIPAL.user_id
            return True
        return JSONResponse(error_envelope("unauthorized", "missing or invalid gateway token"), status_code=401)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if not policy.requires_auth(path):
            return await call_next(request)
        if path.startswith(policy.RUNNER_PREFIX):
            if token_ok(request.headers.get(RUNNER_HEADER), settings.runner_token):
                return await call_next(request)
            return JSONResponse(error_envelope("unauthorized", "missing or invalid token"), status_code=401)
        gateway_reply = self._gateway(request, path)
        if gateway_reply is not None:
            return gateway_reply if isinstance(gateway_reply, JSONResponse) else await call_next(request)
        body_project = await _body_project(request)
        stream_token = request.cookies.get(policy.STREAM_COOKIE) if path == policy.STREAM_PATH else None
        verdict = await run_in_threadpool(
            authorize, bearer_token(request), request.headers.get(OPERATOR_HEADER), request.method,
            path, request.query_params.get("project_id"), body_project, stream_token)
        if verdict.status != 200:
            return await run_in_threadpool(_deny, request, verdict)
        request.state.principal = verdict.principal
        request.state.user_id = verdict.principal.user_id
        return await call_next(request)
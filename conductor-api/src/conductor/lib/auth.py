"""Token authentication. Operator token for the API, a separate token for the host runner."""
import hmac

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from conductor.config import settings

OPERATOR_HEADER = "x-conductor-token"
RUNNER_HEADER = "x-runner-token"


def token_ok(supplied: str | None, expected: str) -> bool:
    return bool(supplied) and hmac.compare_digest(supplied.encode(), expected.encode())


class TokenAuth(BaseHTTPMiddleware):
    """Protects /api/*. Static console files, /health and /ws (self-authenticating) are public."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if not path.startswith("/api/"):
            return await call_next(request)
        if path.startswith("/api/runner/"):
            ok = token_ok(request.headers.get(RUNNER_HEADER), settings.runner_token)
        else:
            ok = token_ok(request.headers.get(OPERATOR_HEADER), settings.api_token)
        if not ok:
            return JSONResponse({"error": "unauthorized", "detail": "missing or invalid token"}, status_code=401)
        return await call_next(request)

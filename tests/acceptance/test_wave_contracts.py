"""Acceptance contract tests for loom-mcp HTTP security and loom-api Alembic migrations."""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

import jwt
import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "security"))
from component_paths import use  # noqa: E402

use("loom-mcp", "loom-common")
from lib.auth import ALGORITHM, TOKEN_PURPOSE  # noqa: E402
from lib.http_security import StreamableHTTPSecurityMiddleware  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
SIGNING_KEY = "fake-test-signing-key-not-a-real-secret-32b"
EXPECTED_RESOURCE = "https://mcp.loom.local/mcp"
METADATA_URL = "https://mcp.loom.local/.well-known/oauth-protected-resource"
ALLOWED_ORIGINS = ("https://console.loom.local",)


class _FakeValkey:
    def __init__(self, revoked: set[str] | None = None) -> None:
        self._revoked = revoked or set()

    def exists(self, key: str) -> int:
        return 1 if key in self._revoked else 0


def _make_token(
    *,
    jti: str = "jti-test-1",
    aud: str = EXPECTED_RESOURCE,
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "agent_id": "agent-1",
        "project_id": "proj-1",
        "attempt_id": "att-1",
        "tool_groups": ["files"],
        "jti": jti,
        "iat": now,
        "exp": now + 300,
        "purpose": TOKEN_PURPOSE,
        "aud": aud,
    }
    return jwt.encode(payload, SIGNING_KEY, algorithm=ALGORITHM)


def _run_asgi_request(
    middleware: StreamableHTTPSecurityMiddleware,
    *,
    path: str = "/mcp",
    query_string: bytes = b"",
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, dict[str, str], dict[str, Any], list[tuple[bytes, bytes]] | None]:
    forwarded_headers: list[tuple[bytes, bytes]] | None = None

    async def downstream(
        scope: dict[str, Any],
        receive: Any,
        send: Any,
    ) -> None:
        nonlocal forwarded_headers
        forwarded_headers = list(scope.get("headers", ()))
        body = json.dumps({"ok": True}).encode("utf-8")
        await send({
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"application/json")],
        })
        await send({"type": "http.response.body", "body": body})

    middleware._app = downstream
    status_code = 0
    resp_headers: dict[str, str] = {}
    body_chunks: list[bytes] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status_code, resp_headers
        if message["type"] == "http.response.start":
            status_code = int(message["status"])
            resp_headers = {
                k.decode("latin-1").lower(): v.decode("latin-1")
                for k, v in message.get("headers", ())
            }
        elif message["type"] == "http.response.body":
            body_chunks.append(message.get("body", b""))

    scope: dict[str, Any] = {
        "type": "http",
        "method": "POST",
        "path": path,
        "query_string": query_string,
        "headers": headers or [],
    }
    asyncio.run(middleware(scope, receive, send))
    payload = json.loads(b"".join(body_chunks).decode("utf-8"))
    return status_code, resp_headers, payload, forwarded_headers


def _build_middleware(valkey: _FakeValkey | None = None) -> StreamableHTTPSecurityMiddleware:
    async def placeholder(scope: dict[str, Any], receive: Any, send: Any) -> None:
        return None

    store = valkey or _FakeValkey()
    return StreamableHTTPSecurityMiddleware(
        placeholder,
        signing_key=SIGNING_KEY,
        valkey_provider=lambda: store,
        allowed_origins=ALLOWED_ORIGINS,
        expected_resource=EXPECTED_RESOURCE,
        resource_metadata_url=METADATA_URL,
    )


@pytest.mark.parametrize(
    "query",
    [b"token=abc", b"access_token=abc", b"session_token=abc", b"api_key=abc"],
)
def test_mcp_rejects_query_string_tokens_with_www_authenticate(query: bytes) -> None:
    mw = _build_middleware()
    token = _make_token()
    status, headers, body, forwarded = _run_asgi_request(
        mw,
        query_string=query,
        headers=[(b"authorization", f"Bearer {token}".encode("ascii"))],
    )
    assert status == 401
    assert forwarded is None
    assert "www-authenticate" in headers
    assert f'resource_metadata="{METADATA_URL}"' in headers["www-authenticate"]
    assert body["error"]["code"] == "unauthorized"


@pytest.mark.parametrize("bad_origin", [b"https://evil.example", b"null", b"http://console.loom.local"])
def test_mcp_rejects_untrusted_origin_with_403(bad_origin: bytes) -> None:
    mw = _build_middleware()
    token = _make_token()
    status, _, body, forwarded = _run_asgi_request(
        mw,
        headers=[
            (b"origin", bad_origin),
            (b"authorization", f"Bearer {token}".encode("ascii")),
        ],
    )
    assert status == 403
    assert forwarded is None
    assert body["error"]["code"] == "forbidden"
    assert body["error"]["field"] == "origin"


def test_mcp_returns_www_authenticate_on_401_and_strips_auth_on_success() -> None:
    mw = _build_middleware()
    status, headers, _, forwarded = _run_asgi_request(mw)
    assert status == 401
    assert forwarded is None
    assert "www-authenticate" in headers
    assert headers["www-authenticate"].startswith("Bearer ")
    assert f'resource_metadata="{METADATA_URL}"' in headers["www-authenticate"]

    token = _make_token()
    ok_status, _, ok_body, ok_forwarded = _run_asgi_request(
        mw,
        headers=[
            (b"origin", b"https://console.loom.local"),
            (b"authorization", f"Bearer {token}".encode("ascii")),
        ],
    )
    assert ok_status == 200
    assert ok_body == {"ok": True}
    assert ok_forwarded is not None
    assert all(k.lower() != b"authorization" for k, _ in ok_forwarded)


def test_alembic_migration_chain_has_single_linear_head() -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(REPO_ROOT / "loom-api" / "migrations"))
    script_dir = ScriptDirectory.from_config(cfg)

    heads = script_dir.get_heads()
    assert len(heads) == 1

    revisions = list(script_dir.walk_revisions(base="base", head=heads[0]))
    assert len(revisions) == int(heads[0])
    for rev in revisions:
        assert not isinstance(rev.down_revision, tuple)
    assert "0020" in {rev.revision for rev in revisions}
    assert revisions[-1].revision == "0001"

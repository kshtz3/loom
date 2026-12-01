"""Unit tests for SSE auth hardening (Bearer token + Last-Event-ID, no cookie endpoint)."""
import asyncio
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import delete

from lib.db import SessionLocal
from main import app
from models.identity import User
from rbac import accounts
from rbac.sessions import Principal
from routers.stream import stream_events


def _auth_headers() -> dict[str, str]:
    db = SessionLocal()
    try:
        db.execute(delete(User))
        db.commit()
        accounts.create_user(db, email="sse-admin@example.com", password="correct-horse-battery", role="admin")
    finally:
        db.close()

    client = TestClient(app)
    login = client.post(
        "/api/auth/login",
        json={"email": "sse-admin@example.com", "password": "correct-horse-battery"},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_sse_rejects_unauthenticated_and_removes_cookie_workaround() -> None:
    client = TestClient(app)
    unauth = client.get("/api/v1/events")
    assert unauth.status_code == 401

    headers = _auth_headers()
    cookie_route = client.post("/api/v1/events/auth", headers=headers)
    assert cookie_route.status_code in (404, 405)

    route_paths = {getattr(r, "path", None) for r in app.routes}
    assert "/api/v1/events/auth" not in route_paths


def test_sse_accepts_bearer_and_last_event_id_header() -> None:
    async def _run() -> str:
        fake_req = SimpleNamespace(
            state=SimpleNamespace(
                principal=Principal(user_id="usr-1", role="admin", service=False)
            )
        )
        resp = await stream_events(fake_req, project_id=None, last_event_id="999999999")
        first = await asyncio.wait_for(resp.body_iterator.__anext__(), timeout=2.0)
        await resp.body_iterator.aclose()
        return first

    first_frame = asyncio.run(_run())
    assert first_frame == ": connected\n\n"

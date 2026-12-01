"""Security hardening sweep (task 11.2): every route rejects forged credentials and the public list is closed."""
import io
import logging

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from loom_common.logging_setup import JsonFormatter, RedactionFilter

from config import settings
from main import app
from rbac import policy

EXPECTED_PUBLIC_PATHS = frozenset({"/api/meta", "/api/auth/login"})
FORGED_HEADERS = [
    {"Authorization": "Bearer forged-token-value-0123456789"},
    {"x-loom-token": "forged-token-value-0123456789"},
    {"Authorization": "Basic Zm9yZ2VkOmZvcmdlZA=="},
]
FAKE_SECRET = "sk-test-FAKE0123456789abcdefghijklmnop"


def _guarded_routes() -> list[tuple[str, str]]:
    found = []
    for route in app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith("/api/"):
            continue
        if route.path in policy.PUBLIC_PATHS:
            continue
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            found.append((method, route.path.replace("{", "").replace("}", "")))
    return found


def test_public_route_list_is_closed() -> None:
    assert policy.PUBLIC_PATHS == EXPECTED_PUBLIC_PATHS


@pytest.mark.parametrize("headers", FORGED_HEADERS)
def test_forged_credentials_never_open_a_route(headers: dict[str, str]) -> None:
    client = TestClient(app)
    routes = _guarded_routes()
    assert len(routes) > 20
    for method, path in routes:
        reply = client.request(method, path, headers=headers)
        assert reply.status_code in (401, 403), f"{method} {path} answered {reply.status_code}"


def test_log_redaction_filter_hides_secrets() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(RedactionFilter())
    handler.setFormatter(JsonFormatter("loom-api-test"))
    logger = logging.getLogger("loom.hardening")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        logger.info("calling provider with Authorization: Bearer %s", FAKE_SECRET, extra={"api_key": FAKE_SECRET})
    finally:
        logger.removeHandler(handler)
    assert FAKE_SECRET not in stream.getvalue()

def test_a_stored_provider_secret_never_appears_in_responses_audit_or_events() -> None:
    client = TestClient(app)
    operator = {"x-loom-token": settings.api_token}
    secret = "sk-test-HARDENING0123456789ZZ"
    created = client.post("/api/credentials", headers=operator, json={"provider": "hardening", "secret": secret})
    assert created.status_code == 201, created.text
    seen = [created.text, client.get("/api/credentials", headers=operator).text,
            client.get("/api/audit", headers=operator).text, client.get("/api/metrics", headers=operator).text]
    events = client.get("/api/events", headers=operator)
    seen.append(events.text)
    assert all(secret not in text for text in seen)
    assert created.json()["masked"].endswith(secret[-4:]) and secret[:-4] not in created.json()["masked"]
    client.delete(f"/api/credentials/{created.json()['id']}", headers=operator)

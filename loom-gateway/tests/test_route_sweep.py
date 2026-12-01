"""Every gateway route except liveness rejects an unauthenticated or forged call (task 11.2)."""
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from main import app

PUBLIC_PATHS = {"/health"}
FORGED = [{}, {"Authorization": "Bearer forged-token-value-0123456789"}, {"x-loom-token": "forged-token-value-0123456789"}]


def test_every_non_public_gateway_route_rejects_unauthenticated_calls() -> None:
    client = TestClient(app, raise_server_exceptions=False)
    checked = 0
    for route in app.routes:
        if not isinstance(route, APIRoute) or route.path in PUBLIC_PATHS:
            continue
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            for headers in FORGED:
                reply = client.request(method, route.path, headers=headers, json={} if method == "POST" else None)
                assert reply.status_code in (401, 403), f"{method} {route.path} answered {reply.status_code}"
                checked += 1
    assert checked >= 15

"""Shared-secret helpers for machine callers (host runner and internal services).

Operator authentication lives in the `rbac` package: individual accounts and session tokens.
"""
import hmac

OPERATOR_HEADER = "x-loom-token"
RUNNER_HEADER = "x-runner-token"
GATEWAY_HEADER = "x-loom-gateway-token"


def token_ok(supplied: str | None, expected: str) -> bool:
    return bool(supplied) and hmac.compare_digest(supplied.encode(), expected.encode())

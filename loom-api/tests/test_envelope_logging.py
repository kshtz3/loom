"""Error envelope, request-id middleware, JSON logging and redaction.

**Validates: Requirements 28.3, 33.1, 37.4**
"""
import io
import json
import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from lib.error_handlers import register_error_handlers
from lib.request_id import RequestIdMiddleware
from loom_common.errors import (
    NotFoundError,
    OrchestratorUnavailable,
    ValidationFailed,
    exception_to_response,
    success_envelope,
)
from loom_common.logging_setup import JsonFormatter, RedactionFilter, request_id_var
from loom_common.redaction import MASK, redact, redact_text

JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.c2lnbmF0dXJlMTIz"


def _missing() -> None:
    raise NotFoundError("no such thing")


def _boom() -> None:
    raise RuntimeError("password=hunter2 leaked")


def _number(value: int) -> dict:
    return success_envelope({"value": value})


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)
    register_error_handlers(app)

    app.add_api_route("/missing", _missing)
    app.add_api_route("/boom", _boom)
    app.add_api_route("/number/{value}", _number)
    return app


def test_loom_error_maps_to_structured_envelope() -> None:
    status, body = exception_to_response(ValidationFailed("bad", field="name"))
    assert status == 422
    assert body == {"data": None, "error": {
        "code": "validation_failed", "message": "bad", "field": "name", "retryable": False}}


def test_retryable_default_and_override() -> None:
    assert exception_to_response(OrchestratorUnavailable("down"))[1]["error"]["retryable"] is True
    assert exception_to_response(NotFoundError("x", retryable=True))[1]["error"]["retryable"] is True


def test_success_envelope_shape() -> None:
    assert success_envelope([1]) == {"data": [1], "error": None}


def test_unknown_exception_does_not_leak_message() -> None:
    status, body = exception_to_response(RuntimeError("secret detail"))
    assert status == 500
    assert body["error"]["code"] == "internal_error"
    assert "secret detail" not in json.dumps(body)


def test_http_layer_uses_envelope_and_request_id() -> None:
    client = TestClient(_app(), raise_server_exceptions=False)
    missing = client.get("/missing", headers={"X-Request-ID": "abc-123"})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    assert missing.headers["x-request-id"] == "abc-123"
    bad = client.get("/number/zzz")
    assert bad.status_code == 422
    assert bad.json()["error"]["field"] == "value"
    boom = client.get("/boom")
    assert boom.status_code == 500
    assert "hunter2" not in boom.text
    assert len(boom.headers["x-request-id"]) == 32


def test_invalid_incoming_request_id_is_replaced() -> None:
    client = TestClient(_app())
    response = client.get("/number/1", headers={"X-Request-ID": "bad id\twith space"})
    assert response.headers["x-request-id"] != "bad id\twith space"
    assert response.json() == {"data": {"value": 1}, "error": None}


def test_redacts_keys_bearer_and_secrets_in_nested_payload() -> None:
    payload = {
        "name": "ok",
        "api_key": "abc",
        "headers": {"Authorization": "Bearer abcdefgh12345678"},
        "items": [{"password": "p"}, f"jwt {JWT}", "sk-abcdefghijklmnopqrstuv"],
        "note": "token=abc123 and AKIAABCDEFGHIJKLMNOP",
        "url": "postgresql://user:pw123@db:5432/x",
    }
    out = redact(payload)
    text = json.dumps(out)
    for leaked in ("abcdefgh12345678", "pw123", JWT, "abc123", "AKIAABCDEFGHIJKLMNOP",
                   "sk-abcdefghijklmnopqrstuv"):
        assert leaked not in text
    assert out["name"] == "ok"
    assert out["api_key"] == MASK
    assert out["items"][0]["password"] == MASK
    assert payload["api_key"] == "abc"


def test_json_log_has_context_and_redacts() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("loom-test"))
    handler.addFilter(RedactionFilter())
    log = logging.getLogger("loom.test.json")
    log.propagate = False
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    token = request_id_var.set("req-1")
    try:
        log.info("auth %s", "Bearer abcdefgh12345678", extra={"task_id": "t1", "api_key": "zzz"})
    finally:
        request_id_var.reset(token)
        log.removeHandler(handler)
    record = json.loads(stream.getvalue())
    assert record["service"] == "loom-test"
    assert record["level"] == "INFO"
    assert record["request_id"] == "req-1"
    assert record["task_id"] == "t1"
    assert record["project_id"] is None
    assert "timestamp" in record
    assert "abcdefgh12345678" not in stream.getvalue()
    assert record["api_key"] == MASK


@settings(max_examples=50)
@given(st.text(alphabet="abcdefghijklmnop0123456789", min_size=8, max_size=40))
def test_bearer_value_never_survives_redaction(secret: str) -> None:
    assert secret not in redact_text(f"Authorization: Bearer {secret}")

"""MCP and gateway clients against fake servers: identity by token only, stop mapping, error mapping."""
import json

import pytest

from conftest import TOKEN, tool_result
from gateway_client import GatewayClient, GatewayError
from mcp_client import McpClient, McpError
from runtime.http import Unreachable, check_url, post_json
from runtime.stop import AuthRejected, StopFlag, StopRequested, is_auth_reply, is_stop_reply


def client(mcp):
    return McpClient(mcp.url, TOKEN, timeout=5)


def test_handshake_then_tool_call_with_token_only(mcp):
    mcp.tools["reporting.report_progress"] = lambda args: {"ok": True, **args}
    result = client(mcp).report_progress("working", 3)
    assert result == {"ok": True, "note": "working", "step": 3}
    methods = [r["body"]["method"] for r in mcp.requests]
    assert methods == ["initialize", "notifications/initialized", "tools/call"]
    assert all(r["auth"] == f"Bearer {TOKEN}" for r in mcp.requests)
    assert mcp.requests[-1]["session"] == "sess-1"
    sent = json.dumps(mcp.requests[-1]["body"])
    assert "agent_id" not in sent and "project_id" not in sent


def test_handshake_runs_once(mcp):
    mcp_client = client(mcp)
    mcp_client.whoami()
    mcp_client.whoami()
    assert [r["body"]["method"] for r in mcp.requests].count("initialize") == 1


def test_report_helpers_use_the_catalog_names(mcp):
    mcp_client = client(mcp)
    mcp_client.report_evidence("command", "ls", {"ok": True})
    mcp_client.report_completion("done")
    mcp_client.report_failure("bad")
    assert [name for name, _ in mcp.tool_calls()] == [
        "reporting.report_evidence", "reporting.report_completion", "reporting.report_failure"]


@pytest.mark.parametrize("status", [401, 403])
def test_refused_token_means_auth_rejected(mcp, status):
    mcp.responder = lambda body, headers: (status, {}, {"error": {"message": "no", "data": {"code": "x"}}})
    with pytest.raises(AuthRejected):
        client(mcp).whoami()


def test_kill_switch_status_means_stop(mcp):
    mcp.responder = lambda body, headers: (423, {}, {"error": {"message": "no", "data": {"code": "x"}}})
    with pytest.raises(StopRequested):
        client(mcp).whoami()


def test_tool_level_kill_switch_error_means_stop(mcp):
    mcp.responder = lambda body, headers: (
        (200, {}, {"result": {}}) if body["method"] == "initialize" else (200, {}, {"result": tool_result(
            {"code": "kill_switch_active", "message": "stopped"}, is_error=True)}))
    with pytest.raises(StopRequested):
        client(mcp).whoami()


def test_other_failures_are_mcp_errors(mcp):
    mcp.responder = lambda body, headers: (400, {}, {"error": {"message": "bad", "data": {"code": "validation"}}})
    with pytest.raises(McpError) as caught:
        client(mcp).whoami()
    assert caught.value.code == "validation"


def test_tool_error_result_is_an_mcp_error(mcp):
    mcp.responder = lambda body, headers: (200, {}, {"result": tool_result({"code": "scope", "message": "no"}, True)})
    with pytest.raises(McpError, match="no"):
        client(mcp).whoami()


def test_structured_content_and_event_stream_replies(mcp):
    def respond(body, headers):
        if body["method"] == "initialize":
            return 200, {}, {"result": {}}
        if body["method"] == "notifications/initialized":
            return 202, {}, None
        if body["params"]["name"] == "x.stream":
            event = 'event: message\ndata: {"jsonrpc": "2.0", "id": 9, "result": {"structuredContent": {"b": 2}}}\n\n'
            return 200, {"Content-Type": "text/event-stream"}, event
        return 200, {}, {"result": {"structuredContent": {"a": 1}}}
    mcp.responder = respond
    assert client(mcp).call("x.y") == {"a": 1}
    assert client(mcp).call("x.stream") == {"b": 2}


def test_unreadable_reply_is_an_mcp_error(mcp):
    mcp.responder = lambda body, headers: (200, {}, "not json")
    with pytest.raises(McpError) as caught:
        client(mcp).whoami()
    assert caught.value.code == "bad_reply"


def test_unreachable_server_is_an_mcp_error():
    with pytest.raises(McpError) as caught:
        McpClient("http://127.0.0.1:9", TOKEN, timeout=1).whoami()
    assert caught.value.code == "unreachable"


def test_non_http_url_is_refused():
    for url in ("file:///etc/passwd", "ftp://x/y", "http://"):
        with pytest.raises(ValueError):
            check_url(url)
    with pytest.raises(ValueError):
        McpClient("file:///x", TOKEN)


def test_gateway_complete_sends_role_attribution_and_token(gateway):
    gateway.replies.append("hi")
    gate = GatewayClient(gateway.url, TOKEN, "orchestrator", 5, {"project_id": "p1"})
    result = gate.complete([{"role": "user", "content": "x"}], max_tokens=50)
    assert result.content == "hi" and result.model == "fake"
    sent = gateway.requests[0]
    assert sent["path"] == "/v1/complete" and sent["auth"] == f"Bearer {TOKEN}"
    assert sent["body"]["role"] == "orchestrator" and sent["body"]["project_id"] == "p1"
    assert sent["body"]["max_tokens"] == 50


def test_gateway_errors(gateway):
    gate = GatewayClient(gateway.url, TOKEN, "orchestrator", 5)
    gateway.responder = lambda b, h: (503, {}, {"data": None, "error": {"code": "x", "message": "down", "retryable": True}})
    with pytest.raises(GatewayError, match="down") as caught:
        gate.complete([{"role": "user", "content": "x"}])
    assert caught.value.retryable
    gateway.responder = lambda b, h: (200, {}, {"unexpected": 1})
    with pytest.raises(GatewayError):
        gate.complete([{"role": "user", "content": "x"}])
    gateway.responder = lambda b, h: (423, {}, {"error": {"code": "kill_switch_active", "message": "stopped"}})
    with pytest.raises(StopRequested):
        gate.complete([{"role": "user", "content": "x"}])
    with pytest.raises(GatewayError):
        GatewayClient("http://127.0.0.1:9", TOKEN, "orchestrator", 1).complete([{"role": "user", "content": "x"}])


def test_post_json_reports_unreachable_and_non_json_bodies(mcp):
    with pytest.raises(Unreachable):
        post_json("http://127.0.0.1:9", {}, "t", 1)
    mcp.responder = lambda b, h: (200, {}, "plain")
    reply = post_json(mcp.url, {}, "t", 5)
    assert reply.status == 200 and reply.json() is None


def test_stop_flag_and_codes():
    flag = StopFlag()
    flag.raise_if_set()
    flag.set("first")
    flag.set("second")
    with pytest.raises(StopRequested, match="first"):
        flag.raise_if_set()
    assert is_stop_reply(423) and is_stop_reply(200, "kill_switch_active") and not is_stop_reply(500, "x")
    assert is_auth_reply(401) and is_auth_reply(403) and is_auth_reply(200, "token_revoked")
    assert is_auth_reply(200, "invalid_token") and not is_auth_reply(423)


def test_same_origin_307_is_followed_with_the_same_post(mcp):
    def respond(body, headers):
        if not mcp.requests[-1]["path"].endswith("/"):
            return 307, {"Location": "/mcp/"}, None
        return 200, {}, {"jsonrpc": "2.0", "id": body.get("id"), "result": tool_result({"agent_id": "a1"})}
    mcp.responder = respond
    assert McpClient(f"{mcp.url}/mcp", TOKEN, 5).whoami() == {"agent_id": "a1"}
    assert {r["path"] for r in mcp.requests} == {"/mcp", "/mcp/"}
    assert all(r["auth"] == f"Bearer {TOKEN}" for r in mcp.requests)


@pytest.mark.parametrize("location", ["http://elsewhere.example/mcp/", "/mcp"])
def test_cross_origin_or_looping_redirect_is_a_configuration_error(mcp, location):
    mcp.responder = lambda body, headers: (307, {"Location": location}, None)
    with pytest.raises(McpError) as caught:
        McpClient(f"{mcp.url}/mcp", TOKEN, 5).whoami()
    assert caught.value.misconfigured and not caught.value.platform_fault


def test_reply_without_result_is_a_platform_fault(mcp):
    mcp.responder = lambda body, headers: (200, {}, None)
    with pytest.raises(McpError) as caught:
        client(mcp).whoami()
    assert caught.value.platform_fault


def test_traceparent_header_propagated_on_mcp_and_gateway(mcp, gateway):
    from runtime.http import is_valid_traceparent

    parent = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
    mcp_client = McpClient(mcp.url, TOKEN, timeout=5, traceparent=parent)
    mcp_client.whoami()
    assert all(is_valid_traceparent(r["traceparent"] or "") for r in mcp.requests)
    assert all(r["traceparent"].startswith("00-4bf92f3577b34da6a3ce929d0e0e4736-") for r in mcp.requests)

    gateway.replies.append("ok")
    gate = GatewayClient(gateway.url, TOKEN, "orchestrator", 5, traceparent=parent)
    gate.complete([{"role": "user", "content": "hi"}])
    tp = gateway.requests[0]["traceparent"]
    assert tp is not None and is_valid_traceparent(tp)
    assert tp.startswith("00-4bf92f3577b34da6a3ce929d0e0e4736-")
    assert tp != parent  # child span_id generated


def test_traceparent_generated_when_omitted(mcp, gateway):
    from runtime.http import is_valid_traceparent

    McpClient(mcp.url, TOKEN, timeout=5).whoami()
    assert all(is_valid_traceparent(r["traceparent"] or "") for r in mcp.requests)

    gateway.replies.append("ok")
    GatewayClient(gateway.url, TOKEN, "orchestrator", 5).complete([{"role": "user", "content": "hi"}])
    assert is_valid_traceparent(gateway.requests[0]["traceparent"] or "")



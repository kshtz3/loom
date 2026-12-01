"""Client for the loom-mcp tool contract. The Session_Token is the only identity the agent presents.

Tools are named `<group>.<tool>` as in the MCP tool catalog. The server derives agent, project and
attempt from the verified token, so no call here sends an identity field. Transport is MCP over
streamable HTTP: JSON-RPC 2.0, with an initialize handshake and an optional Mcp-Session-Id.
"""
from __future__ import annotations

import json
from typing import Any

from runtime.http import Reply, Unreachable, check_url, make_traceparent, post_json
from runtime.stop import AuthRejected, StopRequested, is_auth_reply, is_stop_reply

PROTOCOL_VERSION = "2025-03-26"
SESSION_HEADER = "mcp-session-id"
PLATFORM_CODES = frozenset({"unreachable", "http_error", "bad_reply"})
CONFIG_CODES = frozenset({"misconfigured"})


class McpError(Exception):
    """The MCP server refused or failed a call. `code` is the server's machine-readable reason."""

    def __init__(self, message: str, code: str = "mcp_error") -> None:
        super().__init__(message)
        self.code = code

    @property
    def platform_fault(self) -> bool:
        """True for transport and server faults (unreachable, 5xx, unreadable reply), not a task problem."""
        return self.code in PLATFORM_CODES

    @property
    def misconfigured(self) -> bool:
        """True when the configured endpoint is wrong (it redirects elsewhere), so no retry can help."""
        return self.code in CONFIG_CODES


class McpClient:
    def __init__(self, url: str, token: str, timeout: float = 30.0, traceparent: str | None = None) -> None:
        self._url = check_url(url)
        self._token = token
        self._timeout = timeout
        self._session = ""
        self._ready = False
        self._next_id = 0
        self.traceparent = make_traceparent(traceparent)

    def _rpc(self, method: str, params: dict[str, Any], notify: bool = False) -> Any:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            self._next_id += 1
            payload["id"] = self._next_id
        extra: dict[str, str] = {"traceparent": make_traceparent(self.traceparent)}
        if self._session:
            extra["Mcp-Session-Id"] = self._session
        try:
            reply = post_json(self._url, payload, self._token, self._timeout, extra)
        except Unreachable as err:
            raise McpError(f"loom-mcp unreachable: {err}", "unreachable") from None
        if self._session == "" and SESSION_HEADER in reply.headers:
            self._session = reply.headers[SESSION_HEADER]
        message = _message(reply)
        _raise_for_failure(reply, message)
        if notify:
            return None
        if "result" not in message:
            raise McpError("loom-mcp reply has no result", "bad_reply")
        return message["result"]

    def _ensure_ready(self) -> None:
        if self._ready:
            return
        self._rpc("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                 "clientInfo": {"name": "loom-agent", "version": "1"}})
        self._rpc("notifications/initialized", {}, notify=True)
        self._ready = True

    def call(self, tool: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Call one tool and return its structured result. Raises StopRequested on revocation."""
        self._ensure_ready()
        result = self._rpc("tools/call", {"name": tool, "arguments": arguments or {}})
        data = _tool_data(result)
        if isinstance(result, dict) and result.get("isError"):
            code = str(data.get("code", "tool_error"))
            if is_auth_reply(0, code):
                raise AuthRejected(code)
            if is_stop_reply(0, code):
                raise StopRequested(code)
            raise McpError(str(data.get("message", data)), code)
        return data

    def whoami(self) -> dict[str, Any]:
        return self.call("identity.whoami")

    def report_progress(self, note: str, step: int) -> dict[str, Any]:
        return self.call("reporting.report_progress", {"note": note, "step": step})

    def report_evidence(self, kind: str, summary: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.call("reporting.report_evidence", {"kind": kind, "summary": summary, "data": data or {}})

    def report_completion(self, summary: str) -> dict[str, Any]:
        return self.call("reporting.report_completion", {"summary": summary})

    def report_failure(self, reason: str) -> dict[str, Any]:
        return self.call("reporting.report_failure", {"reason": reason})


def _message(reply: Reply) -> dict[str, Any]:
    """Decode a JSON reply, or the last data event of a text/event-stream reply."""
    text = reply.body.strip()
    if "text/event-stream" in reply.headers.get("content-type", ""):
        events = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
        text = events[-1] if events else ""
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except ValueError:
        raise McpError("loom-mcp sent an unreadable reply", "bad_reply") from None
    return parsed if isinstance(parsed, dict) else {}


def _raise_for_failure(reply: Reply, message: dict[str, Any]) -> None:
    error = message.get("error") if isinstance(message.get("error"), dict) else {}
    detail = error.get("data") if isinstance(error.get("data"), dict) else {}
    code = str(detail.get("code", ""))
    if is_auth_reply(reply.status, code):
        raise AuthRejected(code or f"http {reply.status}")
    if is_stop_reply(reply.status, code):
        raise StopRequested(code or f"http {reply.status}")
    if 300 <= reply.status < 400:
        where = reply.headers.get("location", "elsewhere")
        raise McpError(f"loom-mcp redirected to {where}; check LOOM_MCP_URL", "misconfigured")
    if reply.status >= 400 or error:
        text = str(error.get("message", f"http {reply.status}"))
        raise McpError(text, code or ("http_error" if reply.status >= 500 or not error else "mcp_error"))


def _tool_data(result: Any) -> dict[str, Any]:
    if not isinstance(result, dict):
        return {}
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return structured
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            try:
                parsed = json.loads(str(block.get("text", "")))
            except ValueError:
                return {"message": str(block.get("text", ""))}
            return parsed if isinstance(parsed, dict) else {"value": parsed}
    return {}

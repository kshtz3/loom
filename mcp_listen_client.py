"""MCP Streamable HTTP client for loom-mcp.

Connects to http://localhost:7063/mcp/ with Bearer auth, performs the
MCP initialize handshake, then keeps listening for server messages.
Uses only the Python standard library (no mcp package required).
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any


MCP_URL = os.environ.get("LOOM_MCP_URL", "http://localhost:7061/mcp/")
API_KEY = os.environ.get("LOOM_MCP_API_KEY", "")
PROTOCOL_VERSION = "2025-03-26"
SESSION_HEADER = "mcp-session-id"
POLL_INTERVAL = 2.0


def _headers(session_id: str | None = None) -> dict[str, str]:
    h: dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {API_KEY}",
    }
    if session_id:
        h[SESSION_HEADER] = session_id
    return h


def _rpc(method: str, params: dict[str, Any], session_id: str | None = None,
         notify: bool = False) -> tuple[dict[str, Any] | None, str | None, int]:
    """Send one JSON-RPC message. Returns (message, session_id, status)."""
    payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
    if not notify:
        payload["id"] = int(time.time() * 1000)
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(MCP_URL, data=body, headers=_headers(session_id), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            new_session = resp.headers.get(SESSION_HEADER) or session_id
            status = resp.status
    except urllib.error.HTTPError as err:
        raw = err.read()
        new_session = err.headers.get(SESSION_HEADER) or session_id
        status = err.code
    except Exception as err:  # urllib.error.URLError, socket errors, etc.
        print(f"[mcp] transport error: {err}", file=sys.stderr)
        return None, session_id, 0

    message: dict[str, Any] | None = None
    if raw:
        text = raw.decode("utf-8", errors="replace").strip()
        # Handle text/event-stream (SSE) responses
        if "text/event-stream" in (resp.headers.get("content-type", "") if 'resp' in dir() else ""):
            events = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
            text = events[-1] if events else ""
        if text:
            try:
                message = json.loads(text)
            except json.JSONDecodeError:
                print(f"[mcp] unreadable reply: {text[:200]}", file=sys.stderr)
    return message, new_session, status


def initialize() -> str | None:
    """Perform the MCP initialize handshake. Returns the session id."""
    print("[mcp] sending initialize...")
    message, session_id, status = _rpc(
        "initialize",
        {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "loom-mcp-listener", "version": "1"},
        },
        notify=False,
    )
    if status >= 400 or message is None:
        print(f"[mcp] initialize failed: status={status} message={message}", file=sys.stderr)
        return None
    result = message.get("result", {})
    print(f"[mcp] initialized: protocol={result.get('protocolVersion')} "
          f"capabilities={result.get('capabilities')} session={session_id}")
    # Send notifications/initialized
    _rpc("notifications/initialized", {}, session_id=session_id, notify=True)
    print("[mcp] sent notifications/initialized")
    return session_id


def list_tools(session_id: str) -> None:
    """List available tools."""
    print("[mcp] listing tools...")
    message, _, status = _rpc("tools/list", {}, session_id=session_id)
    if status >= 400 or message is None:
        print(f"[mcp] tools/list failed: status={status} message={message}", file=sys.stderr)
        return
    tools = message.get("result", {}).get("tools", [])
    for tool in tools:
        name = tool.get("name", "?")
        desc = tool.get("description", "")
        print(f"  - {name}: {desc}")


def listen(session_id: str) -> None:
    """Keep the session alive, polling the server for messages."""
    print(f"[mcp] listening on {MCP_URL} (session={session_id}) ... Ctrl+C to stop")
    try:
        while True:
            # A harmless read to keep the session warm and check for server messages
            message, session_id, status = _rpc("tools/list", {}, session_id=session_id)
            if status == 0:
                print("[mcp] transport unreachable, retrying...", file=sys.stderr)
            elif status >= 400:
                print(f"[mcp] poll error: status={status} message={message}", file=sys.stderr)
            else:
                tools = (message or {}).get("result", {}).get("tools", [])
                if tools:
                    print(f"[mcp] {len(tools)} tools available")
            time.sleep(POLL_INTERVAL)
    except KeyboardInterrupt:
        print("\n[mcp] listener stopped by user")


def main() -> None:
    if not API_KEY:
        print("[mcp] ERROR: LOOM_MCP_API_KEY environment variable is not set", file=sys.stderr)
        print("[mcp] Set it and re-run, e.g.:", file=sys.stderr)
        print("[mcp]   $env:LOOM_MCP_API_KEY=\"loom_mcp_your_key_here\"", file=sys.stderr)
        print("[mcp]   python mcp_listen_client.py", file=sys.stderr)
        sys.exit(2)

    print(f"[mcp] connecting to {MCP_URL}")
    session_id = initialize()
    if session_id is None:
        sys.exit(1)
    list_tools(session_id)
    listen(session_id)


if __name__ == "__main__":
    main()

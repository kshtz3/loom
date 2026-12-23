"""MCP Streamable HTTP client for loom-mcp.

Connects to a running loom-mcp endpoint with Bearer auth, performs the
MCP initialize handshake, then keeps listening for server messages.
Uses only the Python standard library (no mcp package required).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any

PROTOCOL_VERSION = "2025-03-26"
SESSION_HEADER = "mcp-session-id"
POLL_INTERVAL = 2.0


def _headers(api_key: str, session_id: str | None = None) -> dict[str, str]:
    h: dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {api_key}",
    }
    if session_id:
        h[SESSION_HEADER] = session_id
    return h


def _rpc(
    mcp_url: str,
    api_key: str,
    method: str,
    params: dict[str, Any],
    session_id: str | None = None,
    notify: bool = False,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Send one JSON-RPC message. Returns (message, session_id, status)."""
    payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
    if not notify:
        payload["id"] = int(time.time() * 1000)
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(mcp_url, data=body, headers=_headers(api_key, session_id), method="POST")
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


def initialize(mcp_url: str, api_key: str) -> str | None:
    """Perform the MCP initialize handshake. Returns the session id."""
    print("[mcp] sending initialize...")
    message, session_id, status = _rpc(
        mcp_url,
        api_key,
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
    _rpc(mcp_url, api_key, "notifications/initialized", {}, session_id=session_id, notify=True)
    print("[mcp] sent notifications/initialized")
    return session_id


def list_tools(mcp_url: str, api_key: str, session_id: str) -> None:
    """List available tools."""
    print("[mcp] listing tools...")
    message, _, status = _rpc(mcp_url, api_key, "tools/list", {}, session_id=session_id)
    if status >= 400 or message is None:
        print(f"[mcp] tools/list failed: status={status} message={message}", file=sys.stderr)
        return
    tools = message.get("result", {}).get("tools", [])
    for tool in tools:
        name = tool.get("name", "?")
        desc = tool.get("description", "")
        print(f"  - {name}: {desc}")


def listen(mcp_url: str, api_key: str, session_id: str) -> None:
    """Keep the session alive, polling the server for messages."""
    print(f"[mcp] listening on {mcp_url} (session={session_id}) ... Ctrl+C to stop")
    try:
        while True:
            message, session_id, status = _rpc(mcp_url, api_key, "tools/list", {}, session_id=session_id)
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
    parser = argparse.ArgumentParser(description="Streamable HTTP listener for loom-mcp")
    parser.add_argument("--url", default="http://localhost:7061/mcp/", help="loom-mcp endpoint URL")
    parser.add_argument("--api-key", required=True, help="Layer-1 scoped LOOM MCP API key")
    args = parser.parse_args()

    print(f"[mcp] connecting to {args.url}")
    session_id = initialize(args.url, args.api_key)
    if session_id is None:
        sys.exit(1)
    list_tools(args.url, args.api_key, session_id)
    listen(args.url, args.api_key, session_id)


if __name__ == "__main__":
    main()

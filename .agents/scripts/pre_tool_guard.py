#!/usr/bin/env python3
"""
Google Antigravity PreToolUse deterministic policy guard for Loom.
Reads hook event payload JSON from stdin and writes decision JSON to stdout.
Hard-blocks:
  1. Raw secret/token literals in commands or written files.
  2. Destructive shell commands (force-push, DB volume wipes, rm -rf on worktrees).
  3. Re-introduction of forbidden external IDE/LSP/DAP dependencies, EventSource
     query-string tokens, or unpatched docker-socket-proxy <= 0.5.0.
"""

import json
import re
import sys

SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{30,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{35}"),
]

DANGEROUS_CMD_PATTERNS = [
    (re.compile(r"\bgit\s+push\b.*(--force|-f\b)"),
     "Force-push is blocked by Loom Git safety policy without human approval."),
    (re.compile(r"\bdocker\s+volume\s+(rm|prune)\b"),
     "Deleting Docker database volumes is prohibited."),
    (re.compile(r"\bDROP\s+DATABASE\b", re.IGNORECASE),
     "Destructive DROP DATABASE requires explicit human approval."),
    (re.compile(r"\brm\s+-rf\s+.*worktree", re.IGNORECASE),
     "Never delete Git worktrees with rm -rf; use 'git worktree remove --force' and 'git worktree prune'."),
    (re.compile(r"\bgit\s+(checkout|switch)\s+(main|master)\b"),
     "Do not switch branches inside an isolated task worktree."),
]

FORBIDDEN_CONTENT_PATTERNS = [
    (re.compile(r"tecnativa/docker-socket-proxy:(0\.[0-5]\.|latest)", re.IGNORECASE),
     "Blocked: Tecnativa/docker-socket-proxy <= 0.5.0 is vulnerable to CVE-2026-78122. Use CetusGuard."),
    (re.compile(r"\b(vscode-languageserver|pylsp|debugpy-dap-bridge|monaco-languageclient)\b", re.IGNORECASE),
     "Blocked: External IDE / LSP / DAP dependencies are permanently prohibited by 03-no-external-ide.md."),
    (re.compile(r"new\s+EventSource\([^)]*(token|api_key|authorization)=", re.IGNORECASE),
     "Blocked: Never pass bearer tokens or API keys in EventSource query strings. Use fetch()-based authenticated SSE."),
]

def respond(decision: str, reason: str = "") -> None:
    payload = {"decision": decision}
    if reason:
        payload["reason"] = reason
    sys.stdout.write(json.dumps(payload))
    sys.exit(0)

def main() -> None:
    raw = sys.stdin.read().strip()
    if not raw:
        respond("allow")

    try:
        event = json.loads(raw)
    except json.JSONDecodeError:
        respond("deny", "Invalid PreToolUse JSON payload; failing closed.")

    tool_call = event.get("toolCall", {})
    tool_name = tool_call.get("name", "")
    args = tool_call.get("args", {}) or {}
    serialized_args = json.dumps(args)

    for pat in SECRET_PATTERNS:
        if pat.search(serialized_args):
            respond("deny", "Potential hardcoded API secret detected in tool arguments. Use secret manager references only.")

    if tool_name == "run_command":
        cmd = str(args.get("CommandLine") or args.get("command") or "")
        for pat, msg in DANGEROUS_CMD_PATTERNS:
            if pat.search(cmd):
                respond("deny", msg)

    if tool_name in ("write_file", "edit_file"):
        for pat, msg in FORBIDDEN_CONTENT_PATTERNS:
            if pat.search(serialized_args):
                respond("deny", msg)

    respond("allow")

if __name__ == "__main__":
    main()

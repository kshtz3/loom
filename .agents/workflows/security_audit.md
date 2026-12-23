---
name: Security & Execution Cell Audit
slash: /audit-sec
description: Verify Credential Cells, CetusGuard mTLS, zero plaintext secrets, CaMeL quarantine, and MCP pins.
mode: plan
---
Perform full AppSec and isolation verification:
- Confirm zero plaintext API keys or DB secrets in worker containers, git diff, or API responses.
- Verify CetusGuard ABNF allowlist and mutual TLS between API and Docker proxy.
- Validate MCP SHA-256 tool pinning and workspace path traversal/symlink guards.

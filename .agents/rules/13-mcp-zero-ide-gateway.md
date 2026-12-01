---
trigger: model_decision
description: 2026 MCP Streamable HTTP security, Layer 1 scoped API keys vs Layer 2 upstream credentials, audience validation, zero token passthrough, and tool pinning.
---

# Loom MCP Gateway Security & 2026 Specification Standard

Apply this specification whenever working on `loom-mcp` or external client integrations.

1. **Streamable HTTP Only:** Expose `loom-mcp` strictly over Streamable HTTP. Reject legacy HTTP+SSE transport. Validate `Origin` headers on every request and return **HTTP 403 Forbidden** on invalid or disallowed origins.
2. **Layer 1 vs. Layer 2 Auth Isolation:**
   - **Layer 1 (Client -> `loom-mcp`):** Authenticate external clients via scoped per-client API keys (`Authorization: Bearer <key>`, hashed at rest, bound to `project_ids`, `allowed_tools`, `rate_limit`, `expires_at`) and optional OAuth 2.1 with CIMD + mandatory PKCE `S256`. Return `HTTP 401` with `WWW-Authenticate` `resource_metadata` headers when unauthenticated. Never accept tokens in URL query parameters.
   - **Layer 2 (`loom-mcp` -> Internal/Upstream Services):** Acquire internal service/gateway credentials strictly inside Loom's trust boundary. **Token passthrough is strictly forbidden.**
3. **Audience Binding & Session Safety:** Validate RFC 8707 `resource` / `aud` matches `loom-mcp`'s canonical URI. Store session state externally in PostgreSQL/Valkey with CSPRNG non-deterministic handles bound to authenticated client identity so `loom-mcp` scales horizontally without state-handle hijacking.
4. **Tool Definition Integrity & Anti-Poisoning:** Sanitize every tool description against hidden Unicode or prompt-injection text. Compute and publish a SHA-256 hash of every tool's schema + description; require explicit version bump and re-approval on any change.
5. **Per-Tool RBAC & Audit:** Every MCP tool validates JSON Schema inputs, typed outputs, caller project/task scope, role permission, risk tier, and approval status, writing immutable audit events before and after execution.

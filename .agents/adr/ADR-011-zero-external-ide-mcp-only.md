# ADR-011: Zero External IDE Integrations and MCP-Only External Access

Status: Accepted (Amended for first-party human-supervised Desktop IDE by ADR-013)

## Context

Previous roadmap drafts (including legacy milestone `M12: Deep IDE Intelligence` and LSP/DAP/ghost-diff subtasks) expanded Loom's scope toward rebuilding an external IDE and IDE extension ecosystem. This dilutes autonomous SDLC delivery, increases security surface area, and conflicts with the requirement that all external communication flow strictly through Loom's authenticated MCP interface.

## Decision

Permanently retire all external IDE integrations (VS Code, Cursor, JetBrains, Eclipse, Windsurf, ACP adapters), Language Server Protocol (LSP) bridges, Debug Adapter Protocol (DAP) adapters, inline AI ghost-diff editors, and legacy milestone `M12`. Restrict Loom Console code/diff/log/preview views strictly to read-only Artifact & Verification Inspection. Route all external client/agent communication exclusively through `loom-mcp` over Streamable HTTP authenticated by scoped Layer 1 API keys (and optional OAuth 2.1 CIMD + PKCE S256), enforcing RFC 8707 audience binding, zero token passthrough, `HTTP 403` invalid-`Origin` rejection, SSRF IP blocklists, and SHA-256 hashed tool pinning.

Consequences:
- `M12` is marked `RETIRED` in `.kiro/specs/loom-platform/tasks.md` and `docs/roadmap.md`.
- `loom-mcp` rejects legacy HTTP+SSE transports and URL query-string tokens.
- External tools cannot bypass `loom-mcp` RBAC, project-scope predicates, or approval gates.

## Alternatives

- Retain M12 Deep IDE Intelligence alongside autonomous orchestration: rejected because maintaining LSP/DAP/editor parity fragments engineering focus and introduces unnecessary RCE/path-traversal surfaces.
- Allow direct REST + IDE plugin bridges outside `loom-mcp`: rejected because it fragments authorization, rate limiting, and audit logging.

## License notes

none (architectural boundary and original `loom-mcp` policy enforcement).

## Revisit trigger

Revisit only if an explicit future product requirement mandates first-party IDE extension distribution with dedicated security review.

# Loom Architecture Gaps

Owning milestone: M8

This document catalogs the concrete security, durable execution, De-IDE, and Console UX gaps identified during the Phase 0 Reality Audit against [LOOM_AUTONOMOUS_SDLC_BLUEPRINT.md](research/LOOM_AUTONOMOUS_SDLC_BLUEPRINT.md) and ADRs `ADR-010`, `ADR-011`, and `ADR-012`. Back to the [index](INDEX.md).

## 1. Security and Isolation Gaps (`ADR-012` and OWASP ASI/AST10)

### 1.1 Docker Socket Proxy Vulnerability (`CVE-2026-78122`)
- **Current state:** `docker-compose.yml` deploys `tecnativa/docker-socket-proxy:v0.4.2`.
- **Gap:** `Tecnativa/docker-socket-proxy <= 0.5.0` is affected by `CVE-2026-78122` (`GHSA-gxmj-gjp2-h2mv`), failing to block `GET /containers/{id}/archive`, `/export`, `/logs`, and `/top` when `CONTAINERS=1`.
- **Target state:** Replace with `CetusGuard` using default-deny ABNF allowlists and mutual TLS (`ADR-012`), plus `gVisor (runsc)` runtime isolation where supported.

### 1.2 Credential-Scoped Execution Cells
- **Current state:** `loom-api/src/containers/` manages generic sandbox containers and egress proxies; `loom-gateway/src/broker.py` resolves project pool credentials per call.
- **Gap:** No per-API-key `--internal` Docker bridge network provisioning, no per-cell Valkey RPM/TPM/cost quota ledger isolation, and no strict Project + Role ACL enforcement per cell.

### 1.3 Gatehouse 7-Step Proxy Pipeline in `loom-gateway`
- **Current state:** `loom-gateway/src/broker.py` performs server-side credential resolution, budget checks, and 429/5xx failover without logging secrets.
- **Gap:** Missing out-of-band container network origin verification, reviewed outbound host/path/method catalog enforcement, immutable pre-log audit that fails closed if the audit store is unreachable, redirect-safe forwarding, and response body secret-echo screening.

### 1.4 Prompt Injection & Skill Supply-Chain Defense
- **Current state:** `loom-api/src/skills/` and `loom-api/src/orchestrator/` lack structural privilege separation and cryptographic skill pinning.
- **Gap:** Missing CaMeL-style Dual-LLM separation (Privileged Planner vs. Quarantined tool-less Explorer emitting provenance-tagged schemas) and OWASP `AST01-AST10` skill vetting (SHA-256 content pinning, publisher signing, no mutable remote URL fetches).

## 2. Durable Execution and Multi-Agent Orchestration Gaps

### 2.1 Transactional Outbox and CAS State Transitions
- **Current state:** `loom-api/src/models/` uses `Mission`, `PlanVersion`, `Task`, `Claim`, `Attempt`, `Evidence`, and `WorkflowCheckpoint`.
- **Gap:** Missing `mission_runs` optimistic compare-and-swap (`version = version + 1`), gapless `mission_events` sequence numbers, and a same-transaction `execution_outbox` claimed via `SELECT ... FOR UPDATE SKIP LOCKED` with deterministic `action_key` idempotency.

### 2.2 13-Role SDLC Fleet and 5-Tier Rulebook Compiler
- **Current state:** `loom-api/src/orchestrator/policy.py` defines a generic PM policy referencing Cline in external IDEs.
- **Gap:** Missing the 13 runtime SDLC role profiles across 7 departments, the 5-tier Rulebook & Open Agent Skill Assignment Compiler (quarantined from Loom Console visual branding), SHA-256 `policy_hash`, downward-only subagent privilege attenuation ($P_{\text{child}} \subseteq P_{\text{parent}}$), 20-step trajectory caps, and 4-gate independent verification (Critic, Challenger, Auditor, Success Auditor).

### 2.3 Parallel Worktree Safety and Single-Writer Schema Lock
- **Current state:** `loom-api/src/models/worktree.py` and `loom-api/src/workspace/` track worktrees.
- **Gap:** Missing pre-flight stale `index.lock` reaping, `PreToolUse` blocks on `git checkout`/`git switch`/`rm -rf` inside worktrees, exclusive `db-migration-owner` lock on `models/**` and `migrations/**`, and a serialized Rebase-and-Verify Merge Queue enforcing `alembic heads == 1`.

## 3. De-IDE and External MCP Interface Gaps (`ADR-011`)

### 3.1 Residual IDE Code in Tree
- **Current state:** `loom-console/src/views/ide-workbench.tsx` (`/ide` route), `loom-mcp/src/ide/` (`tools.py`, `exec_tools.py`), and `loom-api/src/orchestrator/policy.py` (IDE agent references) remain present.
- **Gap:** Violates `ADR-011`, which permanently retires `M12` and all external IDE integrations, LSP/DAP bridges, and manual browser IDE editors.

### 3.2 External Streamable HTTP MCP Hardening
- **Current state:** `loom-mcp/src/server.py` runs `FastMCP(..., transport="streamable-http")` and `loom-mcp/src/lib/auth.py` validates internal HS256 `Session_Token`s with Valkey revocation.
- **Gap:** Missing Layer 1 external client API key auth (`Authorization: Bearer`, hashed at rest, pinned to `project_ids` and tool allowlists), OAuth 2.1 CIMD + PKCE `S256`, RFC 8707 `resource`/`aud` binding, zero token passthrough, `HTTP 403` invalid-`Origin` rejection, SSRF IP blocklists on metadata fetches, and SHA-256 hashed tool pinning.

## 4. Console UX, Type Safety, and Streaming Gaps (`ADR-010`)

- **Surface Sprawl:** `loom-console/src/views/` currently splits workflows across 9 views (`command-center.tsx`, `projects-view.tsx`, `missions-view.tsx`, `tasks-board.tsx`, `agents-view.tsx`, `orchestrator-view.tsx`, `ide-workbench.tsx`, `platform-views.tsx`, `settings-view.tsx`) rather than the 4 consolidated command surfaces (`/command`, `/projects/:id`, `/approvals`, `/governance`).
- **API Type Sync:** `loom-console/package.json` lacks `openapi-typescript` and `openapi-fetch` for compile-time FastAPI `openapi.json` contract verification.
- **Authenticated SSE:** `loom-api/src/routers/stream.py` provides `/api/v1/events/auth` cookie auth for `EventSource`; `loom-console` must use `fetch()`-based SSE with `Authorization: Bearer` and `Last-Event-ID` cursor replay without query-string tokens or `EventSource` workarounds.
- **Telemetry:** Missing OpenTelemetry GenAI Semantic Conventions (`plan`, `invoke_workflow`, `invoke_agent`, `execute_tool`, `chat {gen_ai.request.model}`) across `loom-gateway`, `loom-mcp`, and orchestration loops.

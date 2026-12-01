# Loom Implementation Audit (Phase 0 Reality Audit)

Owning milestone: M8

This audit cross-references [LOOM_AUTONOMOUS_SDLC_BLUEPRINT.md](research/LOOM_AUTONOMOUS_SDLC_BLUEPRINT.md), `.kiro/specs/loom-platform/tasks.md`, and the live codebase (`loom-api/`, `loom-mcp/`, `loom-gateway/`, `loom-agent/`, `loom-console/`, `loom-common/`, `docker-compose.yml`). Back to the [index](INDEX.md).

## 1. Milestone Completion Snapshot

In `.kiro/specs/loom-platform/tasks.md`:
- **Completed (`[x]`):** `M0` (Governance and safety net), `M1` (Product definition), `M2` (Technical definition and ADRs), `M3` (Platform foundation), `M4` (Task registry, scheduler, leases, checkpoints, kill switch, approvals), `M5` (AI provider layer, cost, Nemotron-first router with Ollama fallback), `M6` (Execution sandbox, worktrees, container manager, native agent harness), and `M7` (Scoped-session MCP, credential-segregated pools, sub-agents, hierarchical orchestrator, independent verification).
- **In Progress / Pending (`[ ]` / `[~]`):** `M8` (Dashboard, including Task `8.29`), `M9` (Autonomous lifecycle loop and knowledge memory), `M10` (Hardening, security, observability, backup and DR, live acceptance), `M11` (Multi-Workspace Parallel Orchestration), `M13` (Semantic Codebase Graph & Smart Multi-Provider Routing), `M14` (Signed Plugin Ecosystem & Multi-Node Runner Federation).
- **Retired:** `M12` (Deep IDE Intelligence) is permanently retired per [ADR-011](../.agents/adr/ADR-011-zero-external-ide-mcp-only.md).

## 2. Component Reality Matrix

| Component / Area | Status | Implemented in Codebase | Partial / Drift / Missing |
|---|---|---|---|
| `loom-api` Core & Data | Implemented | 28 router modules under `loom-api/src/routers/`, 19 linear Alembic migrations (`0001_loom_baseline.py` to `0019_skill_version_status.py`), SQLAlchemy 2 models (`work.py`, `coordination.py`, `credential.py`, `agent.py`, `skill.py`, `knowledge.py`, `worktree.py`, `usage.py`, `audit_log.py`). | `models/ide.py` (`TerminalSession`, `Screenshot`) and `routers/terminal.py` still carry IDE-era naming; no `mission_runs` CAS / `mission_events` gapless-seq / `execution_outbox` transactional outbox tables yet. |
| `loom-api` Orchestrator & Swarm | Partial | `loom-api/src/orchestrator/` (`planner.py`, `plan_flow.py`, `lifecycle.py`, `loop_engine.py`, `quality_gates.py`, `sandbox_dispatch.py`, `watchdog.py`) and `loom-api/src/swarm/` (`limits.py`, `sizing.py`, `spawn_guard.py`). | `orchestrator/policy.py` still describes team leads as Cline in Kiro, VS Code, and Antigravity; lacks the 13-role SDLC matrix, 5-tier Rulebook & Skill Assignment Compiler, CaMeL Quarantined Explorer mode, Single-Writer DB Schema Lock, and Rebase-and-Verify Merge Queue. |
| `loom-api` Containers & Sandboxes | Partial | `loom-api/src/containers/` (`manager.py`, `spec.py`, `egress.py`, `egress_proxy.py`, `pool.py`, `policy.py`, `sandbox.py`, `session_token.py`). | `docker-compose.yml` uses `tecnativa/docker-socket-proxy:v0.4.2` (vulnerable to `CVE-2026-78122`), not `CetusGuard`; lacks per-API-key `--internal` Docker bridge provisioning (Credential-Scoped Execution Cells) and `gVisor (runsc)` runtime support. |
| `loom-gateway` AI Proxy | Partial | `loom-gateway/src/` (`broker.py`, `router.py`, `ssrf.py`, `providers/`, `routers/`, `routing/`). Server-side credential resolution via `POST /api/internal/gateway/credential` and 429/5xx failover exist. | Lacks the full 7-step Gatehouse pipeline: out-of-band container network origin verification, outbound host/path/method catalog enforcement, fail-closed immutable pre-log audit, and response secret-echo screening. |
| `loom-mcp` MCP Server | Partial | `loom-mcp/src/server.py` (`FastMCP` with `transport="streamable-http"`), `registry.py`, `lib/auth.py` (HS256 `Session_Token` + Valkey `loom:revoked:jti:` revocation), 10 tool groups. | Still registers `loom-mcp/src/ide/` (`EDITOR_QUALITY_BROWSER_TOOLS`, `TERMINAL_TESTS_BUILD_TOOLS`); lacks external Layer 1 scoped API keys, OAuth 2.1 CIMD + PKCE `S256`, RFC 8707 audience binding, `HTTP 403` bad-`Origin` rejection, and SHA-256 tool pinning. |
| `loom-agent` Harness | Implemented | `loom-agent/src/` (`loop.py`, `mcp_client.py`, `gateway_client.py`, `prompting/`, `runtime/`, `tools/`). | Needs alignment with 20-step trajectory caps, single-retry verification loops, and CaMeL Quarantined mode for untrusted repo/doc parsing. |
| `loom-console` Frontend | Partial / Drift | Already built on React `18.3.1` + TypeScript `5.7.2` + Vite `6.0.3` + Vitest `2.1.8` (`package.json`, `src/app.tsx`, `src/core/api-client.ts`, `src/views/`). | `ADR-005` (vanilla ES modules) was superseded by `ADR-010`; `package.json` lacks `openapi-typescript` and `openapi-fetch`; `src/views/` has 9 scattered views including `ide-workbench.tsx` (`/ide` route) instead of the 4 consolidated surfaces (`/command`, `/projects/:id`, `/approvals`, `/governance`). |
| `loom-common` Shared Lib | Implemented | `loom-common/src/loom_common/` (`errors.py`, `logging_setup.py`, `redaction.py`, `ssrf.py`). | Reused across Python components per `.agents/RULES.md` Section 12.3. |
| Streaming (`loom-api` & `loom-console`) | Partial | `loom-api/src/routers/stream.py` exposes `/api/v1/events` (SSE with `Last-Event-ID`), `/api/v1/events/auth` (cookie for `EventSource`), and `/ws/events`. | `loom-console` must standardize on `fetch()`-based authenticated SSE (`Authorization: Bearer` + `Last-Event-ID`) per `ADR-010`, avoiding `EventSource` cookie/query-token patterns. |

## 3. Immediate Reconciliation Findings

1. **Frontend Stack Contradiction Resolved:** `loom-console/` is already React + TypeScript + Vite. [ADR-010](../.agents/adr/ADR-010-frontend-stack-consolidation.md) formally supersedes `ADR-005` so documentation matches the live codebase.
2. **Legacy IDE Surface Still Present:** Despite retiring `M12` under [ADR-011](../.agents/adr/ADR-011-zero-external-ide-mcp-only.md), `/ide` (`ide-workbench.tsx`), `loom-mcp/src/ide/`, and Cline-in-IDE references in `loom-api/src/orchestrator/policy.py` remain in the tree and require removal or read-only refactoring.
3. **Socket Proxy CVE Exposure:** `docker-compose.yml` pins `tecnativa/docker-socket-proxy:v0.4.2`, which falls under `CVE-2026-78122` (`<= 0.5.0`) and must be replaced with `CetusGuard` per [ADR-012](../.agents/adr/ADR-012-credential-scoped-execution-cells-and-cetusguard.md).

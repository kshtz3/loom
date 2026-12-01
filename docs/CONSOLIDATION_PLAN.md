# Loom Consolidation Plan

Owning milestone: M8

This plan translates [IMPLEMENTATION_AUDIT.md](IMPLEMENTATION_AUDIT.md) and [ARCHITECTURE_GAPS.md](ARCHITECTURE_GAPS.md) into an ordered execution sequence aligned with [ADR-010](../.agents/adr/ADR-010-frontend-stack-consolidation.md), [ADR-011](../.agents/adr/ADR-011-zero-external-ide-mcp-only.md), [ADR-012](../.agents/adr/ADR-012-credential-scoped-execution-cells-and-cetusguard.md), and `.kiro/specs/loom-platform/tasks.md`. Back to the [index](INDEX.md).

## 1. IDE Pruning Manifest (Per `ADR-011`)

The following legacy IDE artifacts must be removed or refactored to read-only inspection:

| Target Path | Action | Replacement / Rationale |
|---|---|---|
| `loom-console/src/views/ide-workbench.tsx` | Delete | Replaced by read-only Artifact & Diff Inspector inside `/projects/:id` (`ADR-010`, `ADR-011`). |
| `/ide` route in `loom-console/src/routes.ts`, `app.tsx`, `shell/app-shell.tsx`, `shell/command-palette.tsx`, `views/command-center.tsx`, `views/projects-view.tsx` | Remove / Redirect | Consolidate navigation into `/command`, `/projects/:id`, `/approvals`, `/governance`. |
| `loom-mcp/src/ide/` (`tools.py`, `exec_tools.py`) and registrations in `loom-mcp/src/registry.py` | Remove / De-scope | Retire editor/LSP/DAP/browser-IDE tools; keep only scoped artifact/test/git tools needed by autonomous agents. |
| `loom-api/src/orchestrator/policy.py` (lines 8-9 Cline/IDE wording) | Refactor | Update to the 13-role autonomous SDLC fleet and `loom-mcp`-only external access. |
| `M12` in `.kiro/specs/loom-platform/tasks.md` and `docs/roadmap.md` | Mark Retired | Permanently retired per `ADR-011`. |

## 2. Phased Execution Plan

| Phase | Alignment | Key Deliverables | Exit Gate |
|---|---|---|---|
| **Phase 0: Reality Audit & De-IDE Pruning** | Task `8.29` (Pre-M8) | Ratify `ADR-010`, `ADR-011`, `ADR-012`; publish `IMPLEMENTATION_AUDIT.md`, `ARCHITECTURE_GAPS.md`, `CONSOLIDATION_PLAN.md`; regenerate `TRACEABILITY.md` (Task `11.5`); execute IDE Pruning Manifest. | Docs index & traceability checks pass; zero `/ide` routes or external IDE bridges remain. |
| **Phase 1: Credential Cells & CetusGuard** | Core Security (`ADR-012`) | Replace `tecnativa/docker-socket-proxy:v0.4.2` with `CetusGuard` (mTLS + ABNF allowlist); implement per-key `--internal` Docker bridges and Valkey quota ledgers; add Gatehouse 7-step proxy pipeline in `loom-gateway` (origin check, host/path catalog, fail-closed audit pre-log, response echo screening); harden worker containers (`--cap-drop=ALL`, `--read-only`, optional `gVisor`). | Cross-cell isolation tests prove Cell A cannot access Cell B network/files/keys; zero plaintext secrets in worker containers. |
| **Phase 2: Zero-IDE `loom-mcp` Hardening** | External Interface (`ADR-011`) | Harden Streamable HTTP `loom-mcp` with Layer 1 scoped API keys, OAuth 2.1 CIMD + PKCE `S256`, RFC 8707 `resource`/`aud` binding, zero token passthrough, `HTTP 403` bad-`Origin` rejection, SSRF IP blocklist, and SHA-256 hashed tool pinning. | Automated MCP security suite passes token-passthrough, audience-mismatch `401`, bad-`Origin` `403`, and tool-tamper tests. |
| **Phase 3: 13-Role Fleet & 5-Tier Rulebook Compiler** | Orchestrator Intelligence | Implement 13 SDLC role profiles, 5-tier Assignment Compiler (excluding Loom Console branding), `policy_hash`, downward-only attenuation ($P_{\text{child}} \subseteq P_{\text{parent}}$), OWASP AST10 skill pinning/vetting, and CaMeL Quarantined Explorer mode. | Property tests verify $P_{\text{child}} \subseteq P_{\text{parent}}$ across 3-level spawns and prompt-injection canary is blocked. |
| **Phase 4: Durable Engine & Merge Queue** | `M9` / `M11` Core | Add `mission_runs` CAS, `mission_events` gapless `seq`, and `execution_outbox` (`SKIP LOCKED` + `action_key`); enforce worktree `index.lock` reaper, `db-migration-owner` schema lock, and serialized Rebase-and-Verify Merge Queue (`alembic heads == 1`). | Crash-recovery and concurrent migration tests pass with zero duplicate side effects and single Alembic head. |
| **Phase 5: Four-Surface Console & `fetch()` SSE** | `M8` (`ADR-010`) | Add `openapi-typescript` + `openapi-fetch` CI type sync; consolidate 9 views into `/command`, `/projects/:id`, `/approvals`, `/governance`; replace cookie `EventSource` with `fetch()`-based `Authorization: Bearer` + `Last-Event-ID` SSE; enforce Zero-Mock UI Law. | `tsc --noEmit`, Vite build, Vitest suite, and live authenticated SSE reconnect tests pass. |
| **Phase 6: Telemetry, Backup/DR & Live Acceptance** | `M10` | Emit OpenTelemetry GenAI Semantic Conventions; execute backup/DR drills, security review, and full live acceptance suite (`D-01` to `D-13`). | `python scripts/verification/dod.py` exits `0` with live acceptance evidence recorded. |

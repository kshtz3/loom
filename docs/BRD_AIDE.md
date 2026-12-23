# AIDE Business Requirements Document (BRD)

Owning milestone: M22

## 1. Executive Summary & Rebrand Scope

**AIDE** (**AI Development Environment**) rebrands and elevates the Loom autonomous engineering control plane into a standalone, cross-platform, AI-first Desktop IDE running natively on **Windows**, **macOS**, and **Linux** (`dev.aide.desktop`).

- **Product Identity:** External product branding, window chrome, installers (`MSI`/`NSIS` on Windows, `DMG` on macOS, `AppImage`/`DEB` on Linux), Console UI headers, and Orchestrator personas transition from Loom to **AIDE** (`AIDE Desktop IDE`, `AIDE Orchestrator`, `AIDE Cloud/Local Gateway`).
- **Infrastructure & Data Preservation:** Internal filesystem component directories (`loom-api`, `loom-mcp`, `loom-gateway`, `loom-agent`, `loom-common`, `loom-console`, `loom-desktop`), environment prefixes (`LOOM_*`), and named PostgreSQL/Valkey volumes (`loom_pg_data`, `loom_valkey_data`, `loom_workspaces`) remain binary-compatible in place to preserve zero-downtime data integrity and pass structural CI verification.

## 2. Strategic Reuse & Open-Source Inspiration Matrix

Per `.agents/RULES.md` Section 8, AIDE adopts vetted MIT/Apache-2.0 runtime dependencies cleanly while implementing platform-specific logic originally from curated open-source architectural patterns:

| Capability Domain | Source Inspiration / Dependency | License & Integration Strategy | Target Surface |
|---|---|---|---|
| Desktop Host & Native WebView | Tauri v2 (`tauri`, `tauri-build`) | Apache-2.0 / MIT direct crate dependency | `loom-desktop` |
| Cross-OS PTY Shell | `portable-pty` + `@xterm/xterm` + `@xterm/addon-fit` | MIT direct dependency; streaming Tauri Channel | `loom-desktop` + `loom-console` |
| OS Credential Vault | `keyring` (Windows Cred Manager, macOS Keychain, Linux Secret Service) | MIT direct dependency; zero secret leakage to WebView | `loom-desktop` |
| Code Editor & Inline Diff | `@monaco-editor/react` + `monaco-editor` | MIT direct dependency bundled locally (offline CSP safe) | `loom-console` |
| Fast Workspace Explorer ("Atlas") | `neondeex/atlas-filemanager` + `fkenmar/atlas` + Rust `ignore` crate | MIT crate dependency (`ignore`); sub-50ms parallel Rust file walk + Valkey symbol/tree cache | `loom-desktop` + `loom-api` |
| Live Animated Topology Canvas | `@xyflow/react` + CSS animated edge packets (`@crazee_ash` flow pattern) | MIT direct dependency; animated multi-column agent DAG (`Incoming -> Orchestrator -> Specialists -> Checkers/Gates`) | `loom-console` |
| Control Room & Multi-Agent UX | `happier-dev/happier` + `skilltreeos` org map + `misael.systems` loop | Original TypeScript/React components implementing `Needs Attention / Working / Pinned`, collapsible tool cards, `Included/Pending/Combined` diffs, mid-session model switching | `loom-console` + `loom-api` |
| 3-Layer Knowledge Wiki + Cache | Karpathy LLM Wiki pattern + PostgreSQL/pgvector + Valkey (Redis) | Original service over PostgreSQL + Valkey hot cache: immutable raw sources, cross-linked Markdown wiki, contradiction/stale checks | `loom-api` (`knowledge`, `services`) |
| Verifier Proof Ledger & Skills | `DeadInternetStudios/100x-engineer-skill`, `obra/superpowers`, `Strix` red-team, MITRE/OWASP skills | Original skill compilation & `verify/ledger.tsv` content-hash proof tracker marking dependent proofs stale on code edits; dual-model review | `skills/` + `loom-api` |
| Voice-First Agent Steering | `pipecat-ai/pipecat`, `livekit/agents`, `k2-fsa/sherpa-onnx`, `cjpais/Handy` | Pluggable push-to-talk Web Audio / Tauri mic input + local STT (`Whisper`/`sherpa-onnx`) or browser Speech API fallback wired to Orchestrator | `loom-console` + `loom-desktop` |
| Long-Context Routing & Models | NVIDIA NIM (`nvidia/nemotron-3.5-super-vl-120b-a12b`), Ollama, OpenRouter (`ERNIE 5.5` / frontier routes) | Native provider adapters inside `loom-gateway` with per-project Credential Cells and usage metering | `loom-gateway` + `loom-api` |

## 3. Core Business Requirements (BR-AIDE)

1. **BR-AIDE-001 (Cross-OS Standalone IDE):** Single native Tauri v2 desktop binary across Windows (`msi`/`nsis`), macOS (`dmg`), and Linux (`deb`/`appimage`), alongside identical browser companion delivery (`loom-console`) using the dual `DesktopBridge` abstraction.
2. **BR-AIDE-002 (Human-Supervised Multi-Agent Loop):** AIDE Orchestrator coordinates autonomous 10-phase closed-loop development (`understand -> research -> requirements -> plan -> execute -> verify -> repair -> integrate -> evaluate -> continue`) across specialist sandboxes (`architect`, `backend`, `frontend`, `challenger`, `auditor`) and MCP-connected external IDE agents (`antigravity-orchestrator`).
3. **BR-AIDE-003 (Orchestrator Status, Assignment & Group Communication):** Orchestrator can query live status of every sandbox container, host runner, and MCP agent, resolve pool capacity accurately (including `sandbox_free`), dispatch non-overlapping worktree tasks, and drive structured `AgentGroupThread` discussions visible in the Agent Social Feed and Trajectory Dock.
4. **BR-AIDE-004 (Unified 5-Region Keep-Alive IDE Workbench):** All 18 platform views operate seamlessly inside a 5-region shell (`ActivityBar`, `Left Sidebar` with Atlas Explorer + Control Room rail + Git SCM, `Center Keep-Alive Workbench` with Monaco Code/Diff + views, `Bottom Drawer` with Local PTY + Sandbox Terminal + Logs + Problems/Ledger, `Right Dock` with Orchestrator Chat + Voice Bar + Animated Topology + Social Threads).
5. **BR-AIDE-005 (Live Animated Agent Architecture Dashboard):** Real-time `@xyflow/react` topology canvas showing agent role tiers, gate boundaries (read-only verifiers, silent failure hunters, single merge controller), live thinking telemetry, and glowing animated edge handoffs driven by a single multiplexed `/api/v1/events` SSE stream.
6. **BR-AIDE-006 (Atlas Fast Explorer & Valkey Hot Cache):** Rust parallel filesystem scanner (`ignore` crate) and RepoMap indexer expose sub-100ms tree/symbol lookup cached in Valkey (Redis) with automatic invalidation on file writes or git commits.
7. **BR-AIDE-007 (3-Layer LLM Wiki Knowledge Engine):** Persistent PostgreSQL + pgvector + Valkey indexed workspace memory storing raw artifacts, synthesized Markdown wiki pages with cross-references, contradiction detection, and automated write-back after completed missions.
8. **BR-AIDE-008 (Formal Verification & Stale-Proof Ledger):** `FourGateVerifier` (Critic, Challenger, Auditor, Success Auditor) plus `verify/ledger.tsv` hash tracking ensure modified files invalidate affected proofs until re-verified cleanly without mocked passes.
9. **BR-AIDE-009 (Voice Agent Steering):** Operator push-to-talk dictation in the Right Dock transcribes spoken directives via configured local/gateway STT endpoint (with graceful Web Speech API fallback) and streams concise spoken summaries when enabled.
10. **BR-AIDE-010 (Zero-Credential Sandboxes & Exclusive Human Elevation):** AI sandboxes receive short-lived `LOOM_SESSION_TOKEN` JWTs only, zero API keys, zero Docker socket access (`CetusGuard`), and zero access to host admin terminals. Host UAC/AppleScript/Polkit elevation is restricted strictly to confirmed desktop operator UI actions and audited via `POST /api/audit/desktop-event`.

## 4. Agentic Swarm Distribution & Wave Architecture

| Wave | Swarm Agents / Shards | Exclusive Disjoint File Scope | Verification & Exit Criteria |
|---|---|---|---|
| **Wave 0 & 1** | Principal Architect + DB Migration Owner | `.agents/adr/ADR-013*`, `docs/BRD_AIDE.md`, `hygiene/limits.toml`, `loom-api/src/models/*`, `0025_*` migration | Single linear Alembic head `0025`, `hygiene.run_all` docs/deps green |
| **Wave 1.5** | Security + Frontend Contract Freeze | `docs/api-contracts.md`, `loom-console/src/core/desktop-bridge.ts`, `loom-desktop/src-tauri/capabilities/*` | Typed IPC channels and `"main"` vs `"preview"` capability lock |
| **Wave 2 (B1, B2, B3)** | Orchestrator Eng + Backend Security Eng + Gateway/MCP/Agent Eng | `loom-api/src/orchestrator/**`, `loom-api/src/services/**`, `loom-api/src/routers/**`, `loom-gateway/**`, `loom-mcp/**`, `loom-agent/**` | Live Nemotron fallback/broker green, `pool_members` populated, SSE `/api/v1/events`, Wiki/Valkey cache, Verifier Ledger, OpenAPI schemas green |
| **Wave 3 (Desktop)** | Tauri Rust Hardening Engineer | `loom-desktop/src-tauri/**` | `pty.rs`, `elevation.rs`, `keychain.rs`, `atlas.rs`, `proxy.rs`, AIDE branding & installers |
| **Wave 4 (F0-F3 UI)** | Frontend UX Eng + Nemotron View Shards | `loom-console/src/**`, `loom-console/css/**`, `loom-console/index.html` | AIDE UI rebrand, 5-region shell hosting 18 views, Monaco/XTerm, `@xyflow/react` animated topology, Atlas Explorer, Voice bar, all view files <=450 lines, `tsc --noEmit && vitest` |
| **Wave 5 (Verify & Self-Dev)** | QA Challenger + Release Integrator + Live AIDE Swarm | Cross-stack integration, Postgres migration `0025`, live Docker rebuild, self-development mission | Zero-finding `hygiene.run_all`, passing pytest + vitest, live Nemotron sandbox execution, Chrome UI verification, active self-development mission |

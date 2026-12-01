---
trigger: glob
globs: "loom-console/**, **/*.ts, **/*.tsx, **/*.js, **/*.css"
description: Loom Console 4-surface UX consolidation, ADR-005/Task-9.1 reconciliation, OpenAPI type safety, and fetch-based authenticated SSE standards.
---

# Loom Console Frontend & UX Engineering Standards

1. **Stack Reconciliation Gate:** Inspect `loom-console/` during Phase 0. If superseding ADR-005 (Vanilla Web Components) with React + TypeScript + Vite (Task 9.1), record ADR-009 first and remove dead conflicting scaffolding cleanly. Never mix React components and legacy vanilla JS views in production.
2. **Four-Surface Information Architecture (End Fragmentation):** Consolidate all UI routes strictly into:
   - `/command` -- Command Center (Portfolio health, active Missions, spend/quota, Kill Switch, urgent approvals).
   - `/projects/:id` -- Project Autopilot (Orchestrator brief + DAG plan, Swarm Roster, Live Append-Only Message Board, Interactive Trajectory Graph, slide-over Artifact/Diff Inspector).
   - `/approvals` -- Approvals & Evidence Vault (raw diffs, exact commands, risk tier, real test/Sonar logs--defeating ASI09 trust exploitation).
   - `/governance` -- Governance & Cells (API Key Credential Cells, Rulebooks & Skills Registry, 13 SDLC Roles, external `loom-mcp` API keys, infra health).
3. **Typed API Contracts:** Generate TypeScript types directly from FastAPI's `openapi.json` via `openapi-typescript` + `openapi-fetch` in CI so backend/frontend drift fails at compile time.
4. **Authenticated SSE Rule:** NEVER use native browser `EventSource` with query-string tokens. Use `fetch()`-based SSE sending `Authorization: Bearer` headers and `Last-Event-ID` cursor replay on reconnect.
5. **Zero-Mock Policy & Accessible Design:** Render live API state only. Every panel requires clear loading, empty, and actionable error states. Keep visual hierarchy calm, high-contrast, keyboard-navigable, and free of decorative theme bloat.

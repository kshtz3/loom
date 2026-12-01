# Loom Supervisor Control Center & AI Communication UI/UX Specification

## 1. Design Philosophy: Antigravity / Gemini-Chat-Grade Supervision

Loom Console is the **Supervisor Control Center** where a single developer steers an entire autonomous software company across multiple workspaces. Rather than twenty fragmented admin pages or a manual browser IDE, the interface follows a **4-Surface Mission Control** architecture paired with an **Antigravity / Gemini-Chat-style live communication & trajectory stream**:

1. **Command Center (`/command`)**: Portfolio-wide health, active Missions, per-key Credential Cell spend & quota gauges, Parallel Agent Map, urgent Approval banner, and global Kill Switch.
2. **Project Autopilot (`/projects/:id`)**: Unified 3-pane workspace cockpit:
   - **Left Pane**: Objective composer, natural-language Supervisor Steering, and live **Step Checklist** (`pending` / `in_progress` / `done` / `failed`).
   - **Center Pane**: **Antigravity-style AI Chat & A2A Stream** featuring collapsible **Reasoning & Tool-Call Cards**, live **Swarm Roster**, **Append-Only Inter-Agent Message Board** (showing role-to-role handoffs like `Architect -> Backend -> Challenger`), and an **Interactive Trajectory Timeline**.
   - **Right Slide-Over Drawer**: Read-only **Artifact, Diff & Evidence Inspector** (Git diffs, test stdout, Sonar findings, container logs, sandbox preview -- strictly for supervision, zero manual IDE/LSP/DAP).
3. **Approvals & Evidence (`/approvals`)**: Risk-tiered Human-in-the-Loop inbox (anti-ASI09 defense: displays raw diffs, exact untruncated commands, blast radius, and Integrity verdict) plus immutable Evidence Vault.
4. **Governance & Cells (`/governance`)**: Tabbed configuration hub for API Key Credential Cells, 5-Tier Rulebooks & Open Agent Skills, 13 SDLC Role Profiles, external `loom-mcp` Scoped API Keys, Scheduler, and 13 Symmetrical Color Themes.

## 2. Smart UI Patterns (2026 Supervisor Control Plane)

- **Canvas / Transcript Separation**: Long-running code diffs, plans, and evidence render in a dedicated right-hand Artifact Inspector drawer so the AI Chat remains focused on steering and status.
- **Collapsible Tool & Reasoning Cards**: Tool calls (`git.diff`, `tests.run`, `quality.sonar_scan`) and agent reasoning collapse into compact single-line pills with status badges, expanding on click to inspect arguments and stdout.
- **Real-Time Authenticated SSE**: Powered by `fetch()`-based `subscribeSse("/api/v1/events", ...)` with `Authorization: Bearer` headers and `Last-Event-ID` cursor replay (zero native `EventSource`, zero query-string tokens, zero mocked metrics).
- **Contract-Safe Client**: TypeScript types generated from FastAPI `openapi.json` via `openapi-typescript` + `openapi-fetch`.
- **4-Rule Button Hierarchy & Accessibility**: 1 Primary CTA per card/view, `SearchableSelect` for 10+ option lists, WCAG contrast across all 13 themes, and zero inline CSS (`hygiene/check_no_inline_css.py`).

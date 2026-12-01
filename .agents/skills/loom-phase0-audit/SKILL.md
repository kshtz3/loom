---
name: loom-phase0-audit
description: Performs a comprehensive read-only Phase 0 audit of the Loom repository, database migrations, frontend stack contradiction (ADR-005 vs Task 9.1), external IDE remnants, and security gaps. Use at campaign start before modifying any application code. Do NOT use for writing feature code or deploying services.
license: MIT
metadata:
  owner: loom-architecture
  version: "1.0.0"
---

# Loom Phase 0 Read-Only Implementation Audit

## Objective
Establish ground-truth reality across the entire repository and produce three durable audit artifacts without modifying production source code.

## Prerequisites
- Read access to the repository root, `.agents/`, `.kiro/specs/loom-platform/`, and `docs/`.
- Confirm no raw credentials exist in environment or checked-in files.

## Step-by-Step Procedure
1. **Inventory Services & Boundaries:** Map actual directories and entrypoints for `loom-api`, `loom-gateway`, `loom-mcp`, `loom-agent`, `loom-console`, and `loom-common`. Note any duplicated logic or dead stubs.
2. **Audit Specifications vs. Code:** Read `.kiro/specs/loom-platform/requirements.md`, `design.md`, and `tasks.md`. Classify every requirement and `[x]` task as: `Verified`, `Unverified`, `Partial`, `Disconnected`, `Missing`, `Broken`, or `Contradictory`.
3. **Inspect Frontend Contradiction:** Inspect `loom-console/` (`package.json`, `vite.config.*`, `.tsx`/`.ts` vs vanilla `.js` Web Components) to resolve ADR-005 vs Task 9.1 empirically. Draft `ADR-009` recommendation.
4. **Catalog External IDE & M12 Remnants:** Grep for LSP, DAP, ghost diffs, VS Code/Cursor/JetBrains/ACP integrations, and M12 tasks. List every file/route/task to remove.
5. **Audit Security & Isolation Posture:** Check Docker daemon access (flag raw `/var/run/docker.sock` or `Tecnativa/docker-socket-proxy <= 0.5.0` for CVE-2026-78122), plaintext key handling, MCP transport/auth, and Alembic heads (`alembic heads`).
6. **Check Live Deployment (Read-Only Only):** If an authenticated read-only health endpoint is configured via environment variables (never hardcoded), verify version/schema parity; otherwise mark live deployment state as `Unverified`.
7. **Write Deliverables:** Produce:
   - `docs/IMPLEMENTATION_AUDIT.md`
   - `docs/ARCHITECTURE_GAPS.md`
   - `docs/CONSOLIDATION_PLAN.md`

## Verification Checklist
- Zero application code files were modified (`git diff --stat` shows only audit docs).
- Every claim cites exact `file:line` paths or command output.
- All mock/placeholder endpoints and UI screens are explicitly flagged.

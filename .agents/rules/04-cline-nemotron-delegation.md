---
trigger: always_on
description: Global delegation and cross-check protocol for triggering Cline-Nemotron worker suites on repetitive, sharded, or verification tasks.
---

# Cline-Nemotron Delegation & Cross-Check Protocol

1. **Purpose & Role:**
   Treat **Cline-Nemotron** (`cline` CLI configured with Nemotron, or the `cline-nemotron-worker` subagent when running inside Antigravity) as an additional high-throughput engineering and verification suit to drive work thoroughly, impeccably, and with independent cross-checks.

2. **When to Trigger Cline-Nemotron Suites:**
   - **Repetitive / Sharded Work:** Multi-file boilerplate, batch unit/snapshot test generation, type-annotation/docstring sweeps, repetitive UI component migrations, schema-to-UI wiring across 3+ files, and bulk lint/hygiene remediation.
   - **Additional Effort & Cross-Checks:** Independent second-opinion diff audits, edge-case test generation, regression matrix verification, and post-edit parity checks between backend OpenAPI/Pydantic contracts and frontend consumers.

3. **When NOT to Delegate to Cline-Nemotron:**
   - Never delegate exclusive single-writer Alembic migrations (`alembic/versions/**`), core security/auth/cryptographic boundaries, or unresolved architectural decisions (`ADR` authoring). Keep those in `db-migration-owner`, `security-isolation-auditor`, and `sdlc-architect`.

4. **Mandatory 4-Part Delegation Contract:**
   Every dispatched Cline-Nemotron worker or shard MUST receive:
   - **Objective:** Single concrete deliverable.
   - **Output Schema / Files:** Exact files to create or edit (strictly disjoint across parallel shards, max 2-5 concurrent writers).
   - **Permitted Tools & Rules:** Must obey `AGENTS.md`, `.agents/RULES.md`, zero em-dashes, zero inline CSS, <=500 lines/file, <=80 lines/function, and zero plaintext secrets.
   - **Stop & Verification Condition:** Exact test/lint/hygiene command that must pass before reporting completion (max 20 steps, 1 targeted retry on semantic failure).

5. **Execution & Fallback:**
   - **Direct Cline (Nemotron) Session:** When the user wants work driven in their open Cline IDE/CLI session (`nvidia/nemotron-...`), prepare a ready-to-run sharded 4-part brief (or invoke `cline` CLI if available on `PATH`).
   - **Autonomous Antigravity Fallback:** When executing autonomously without direct access to the Cline IDE webview, dispatch `invoke_subagent` with `TypeName: "cline-nemotron-worker"` (or `"self"` with `Model: "flash"`) in parallel shards using the exact same 4-part contract.

6. **Mandatory Double Cross-Check Gate:**
   - **Pass 1 (Worker Self-Check):** Run shard unit tests, type checks (`tsc --noEmit`), and `python -m hygiene.run_all`.
   - **Pass 2 (Independent Cross-Check):** A separate reviewer/verifier inspects `git diff`, checks for mocked/skipped assertions, and re-runs the combined test suite before marking any task complete.

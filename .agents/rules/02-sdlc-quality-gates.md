---
trigger: always_on
description: Full-company SDLC engineering standards, bounded swarm concurrency, 20-turn halt ceilings, 4-gate anti-mocking verification, and Sonar quality thresholds.
---

# SDLC Quality Gates & Bounded Multi-Agent Engineering Rules

1. **Bounded Swarm Concurrency:** Do not spawn subagents for trivial tasks. Cap concurrent write-capable workers at **2-5 per project wave** on strictly disjoint file paths. Serialize work whenever files, shared routers, or DB schemas overlap.
2. **Trajectory & Retry Guardrails:**
   - Enforce a soft ceiling of **20 model steps** per task attempt; decompose larger work recursively into sub-milestones.
   - Pair every worker with an independent verification gate (deterministic test runner or cross-family reviewer) allowing **at most 1 targeted retry** on complex semantic failures (2 max for deterministic lint/type fixes) before escalating to the orchestrator or operator.
3. **Four Anti-Mocking Verification Gates (Mandatory Before Milestone Closure):**
   - **Critic:** Independent architecture, logic, and style review.
   - **Challenger:** Adversarial edge-case, security, and failure-path tests.
   - **Auditor:** Verifies real command stdout/exit codes against Integrity Mode; blocks mocked/skipped/stubbed passes.
   - **Success Auditor:** End-to-end acceptance check against acceptance criteria.
4. **Hard Code Quality Thresholds (Sonar / Hygiene CI):**
   - Full Python type annotations and strict TypeScript (`tsc --noEmit`).
   - Minimum **80% test coverage** on all new code.
   - Maximum **3% code duplication** on new code.
   - Maximum **cognitive complexity of 15** per function/method.
   - **Zero** new critical or blocker static-analysis/security issues.
   - Parameterized SQL only (zero raw SQL string interpolation); structured parameterized logging with secret redaction.
5. **Real Evidence Only:** Never mark a task complete because code compiles or a UI screen renders. Attach executed command output, test counts, and diff scope verification to the task evidence record.

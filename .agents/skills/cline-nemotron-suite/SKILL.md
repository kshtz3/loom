---
name: cline-nemotron-suite
description: Orchestrates Cline-Nemotron worker suites for repetitive multi-file engineering tasks, batch test generation, and independent double cross-checks. Use when fanning out repetitive or cross-check work across disjoint files. Do NOT use for single-writer Alembic migrations or core security/crypto design.
license: in-house
metadata:
  owner: loom-orchestration
  version: "1.0.0"
---

# Cline-Nemotron Suite & Cross-Check Playbook

## Objective
Multiply engineering throughput and verification depth by dispatching bounded shards (`2-5` concurrent workers) to Cline-Nemotron (`cline` CLI + Nemotron or `cline-nemotron-worker` subagents) with strict file ownership and double cross-checking.

## Step-by-Step Procedure
1. **Shard Cleanly:** Partition the repetitive or verification work into `2-5` strictly disjoint file sets (no two workers edit the same file or shared barrel/router).
2. **Brief Each Worker:** Provide the mandatory 4-part contract (Objective, Output Files, Permitted Tools/Rules, Stop & Verification Command).
3. **Execute & Verify (Pass 1):** Each worker executes its shard, runs local tests/typechecks, and reports exact command output.
4. **Independent Cross-Check (Pass 2):** Dispatch a separate cross-check pass (a different `cline-nemotron-worker` or `qa-challenger-verifier`) to inspect `git diff`, verify edge cases, confirm zero mocked/skipped tests, and run `python -m hygiene.run_all` across the merged result.
5. **Escalate Cleanly:** Allow at most 1 targeted retry on semantic errors (2 on deterministic lint/type errors) before escalating to the main orchestrator.

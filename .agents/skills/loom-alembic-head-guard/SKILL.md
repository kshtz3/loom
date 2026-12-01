---
name: loom-alembic-head-guard
description: Validates that PostgreSQL Alembic migration history maintains a single linear head against the latest main branch and passes clean upgrade/downgrade tests. Use before committing or merging any schema or migration branch. Do NOT use for non-database frontend or documentation changes.
license: MIT
metadata:
  owner: loom-database
  version: "1.0.0"
---

# Alembic Linear-Head & Migration Safety Guard

## Objective
Prevent silent parallel-worktree Alembic split-head failures where two concurrent branches share the same `down_revision`, merge cleanly in Git, and break `alembic upgrade head` in production.

## Step-by-Step Procedure
1. **Sync Target Base:** Inside the task worktree (never using `git checkout` onto `main`), run `git fetch origin main` and rebase onto `origin/main` or test-merge in a temporary detached index.
2. **Count Active Heads:** Execute `alembic heads --verbose` in the project virtual environment.
3. **Enforce Linear Constraint:**
   - If head count == 1: proceed to Step 4.
   - If head count > 1: **HARD FAIL**. Do NOT run `alembic upgrade heads` as a workaround and do NOT silently create merge revisions without inspecting both migrations. Re-point the new migration's `down_revision` to the current `main` head, inspect both schemas for table/column conflicts, and re-run Step 2.
4. **Round-Trip Verification:** Against an isolated ephemeral PostgreSQL test database (`app_mig_test_<id>`), run:
   - `alembic upgrade head`
   - `alembic downgrade -1`
   - `alembic upgrade head`
5. **Clean Up:** Drop the temporary test database and record exact revision IDs in the task evidence log.

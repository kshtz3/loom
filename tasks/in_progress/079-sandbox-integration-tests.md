# Task 7.9 — Sandbox integration tests

## Priority
High — sandbox security is a core guarantee (no cross-project file read, no Docker socket, worktree isolation)

## Objective
Write integration tests proving sandbox hardening: no cross-sandbox file access, denied read/write outside worktree, no Docker socket inside sandbox, OOM recorded, mount path rejection.

## Current State
- Sandbox infra exists: loom-api/src/containers/manager.py, sandbox.py, engine.py, policy.py, spec.py, views.py, leases.py
- Scheduler (task 5.14) and dispatcher (task 7.8) are implemented
- Docker is available (loom-docker-proxy running on internal network)
- No sandbox integration tests exist yet

## Required Changes
- Create loom-api/tests/test_sandbox_integration.py
- Tests: cross-sandbox isolation, out-of-worktree denial, no docker socket, OOM recording

## Dependencies
- loom-db, loom-redis running (confirmed healthy)
- loom-docker-proxy running

## Acceptance Criteria
- Tests run against live Docker via container mount
- Cross-project sandbox isolation enforced
- Worktree boundary enforced
- No Docker socket inside sandbox

## Verification Procedure
- Run via docker exec against loom-api container with mounted test

## Completion Status
in_progress
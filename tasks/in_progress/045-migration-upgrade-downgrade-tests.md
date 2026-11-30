# Task 4.5 — Migration upgrade and downgrade tests with seeded data

## Priority
High — foundational (migrations underpin all data work)

## Objective
Write tests that seed a database at a previous revision, apply a new revision, assert zero row loss in every affected table, then downgrade and re-check.

## Current State
- Migrations 0001..0018 exist in loom-api/migrations
- No migration upgrade/downgrade round-trip tests exist yet
- Requirement 36.3, 36.4

## Required Changes
- Create loom-api/tests/test_migration_roundtrip.py (or in tests/)
- Seed data at base revision, upgrade head, verify row preservation
- Downgrade, verify state

## Dependencies
- loom-db running (confirmed healthy)
- Alembic available

## Implementation Plan
1. Inspect migration structure (0001 baseline, latest head)
2. Write test using Alembic command API against loom-test or a temp DB
3. Verify upgrade preserves seeded rows; downgrade reverses cleanly

## Acceptance Criteria
- Test runs against live loom-db via Docker container
- Upgrade → row counts preserved
- Downgrade → clean reversal
- Hygiene passes for new file

## Verification Procedure
- Run via docker exec against loom-api container with mounted test

## Completion Status
in_progress
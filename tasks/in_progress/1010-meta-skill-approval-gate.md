# Task 10.10 — Unit tests for the meta-skill approval gate (depends on 10.9)

## Priority
High — completes the skill meta-skill workflow (Requirements 48.3)

## Objective
Assert a `pending` Skill_Version is never returned by `route_skills` before Approval, and is eligible immediately after Approval.

## Current State
- SkillVersion model has NO `status` column (all versions treated as active)
- `load_candidates`/`route_skills` do not filter by version status
- Task 10.9 (meta-skill proposal workflow) not yet implemented

## Required Changes (10.9 then 10.10)
- Migration 0019: add `status` column to skill_versions (pending/active, default active)
- SkillVersion model: add `status` field
- `load_candidates`: filter to status='active' only
- `import_skill`/meta-skill proposal: new versions default to 'pending'
- Approval promotion: promote pending → active
- Unit tests: pending version excluded before approval, eligible after

## Dependencies
- loom-db running (confirmed)
- Approvals module exists

## Implementation Plan
1. Create migration 0019_skill_version_status
2. Add status column to SkillVersion model (default 'active')
3. Filter load_candidates to active versions
4. Add promotion function
5. Write test_skill_meta_approval.py (task 10.10)

## Acceptance Criteria
- Pending Skill_Version never returned by route_skills/select_skills
- After approval promotion, version is eligible
- Existing skill tests still pass (default active)
- Hygiene passes

## Completion Status
in_progress (blocked on 10.9 implementation which I will do as part of this)
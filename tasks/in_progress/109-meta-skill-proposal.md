# Task 10.9 — Implement skill outcome tracking and meta-skill proposal workflow

## Priority
High — completes the skill meta-skill learning loop (Requirements 48.1-48.3)

## Objective
Implement the meta-skill proposal path: an in-house meta-skill reads aggregated skill_outcomes evidence and writes a proposed Skill edit or new Skill as a pending Skill_Version that route_skills never selects until an operator Approval promotes it.

## Current State
- SkillOutcome model and table exist (skill_outcomes)
- SkillVersion model has `status` column (default "active") from migration 0019
- `load_candidates` filters to `status='active'` only
- Approval executor `skill_version_promote.py` promotes pending → active on grant
- Test `test_skill_meta_approval.py` verifies pending excluded until approval

## Required Changes
- Add `propose_skill_edit()` to `skills/registry.py` that creates a pending Skill_Version
- The function takes a Skill id, proposed frontmatter/body changes, and creates a new version with status="pending"
- Wire into the approval system: target is `skill_version:{version_id}`

## Dependencies
- Migration 0019 (done)
- SkillVersion.status column (done)
- Approvals module (done)

## Acceptance Criteria
- `propose_skill_edit` creates a new Skill_Version with status="pending"
- The pending version is not returned by `route_skills`/`load_candidates`
- After approval, the version becomes active and is eligible
- Existing skill tests still pass

## Verification Procedure
- Run skill tests against live DB
- Hygiene passes

## Completion Status
in_progress
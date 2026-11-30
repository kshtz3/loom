---
name: migration-safety
description: Database schema migration safety checks for Alembic revisions, backwards compatibility, and verified backups.
license: in-house
---

# Migration Safety Procedure

1. Verify a recent verified backup exists before running any destructive or schema-altering migration.
2. Confirm the Alembic `down_revision` forms a single linear chain with no multiple heads.
3. Prefer additive, nullable, or defaulted columns before removing legacy columns.
4. Test both `upgrade` and `downgrade` paths against a non-production database.
5. Keep migration scripts idempotent and free of application-model imports that drift.

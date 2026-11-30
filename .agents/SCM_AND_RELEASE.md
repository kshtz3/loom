# Source Control and Release

## 1. Standards followed

| Standard | Use in Loom |
|---|---|
| Semantic Versioning 2.0.0 | The `VERSION` file is the single source of truth. Service packages read it, and a check confirms they agree |
| Keep a Changelog 1.1.0 | `CHANGELOG.md` with Added, Changed, Deprecated, Removed, Fixed and Security sections |
| Conventional Commits 1.0.0 | Commit types `feat`, `fix`, `refactor`, `docs`, `test`, `chore`, `ci`, `perf`, with an optional scope |

## 2. Branches

- `main` is always releasable. Direct pushes are not allowed once the pull-request workflow exists.
- Work happens on short-lived branches named `<type>/<short-topic>`, for example `feat/claim-service`.
- Agent task worktrees use `task/<task_id>` branches created by the workspace module. They merge through the same review path as human branches.
- Never force-push a shared branch. Never rewrite published history.

## 3. Commits

- Format: `<type>(<scope>): <summary>` in the imperative, with a body when the reason is not obvious.
- One logical change per commit. Do not mix a refactor with a feature.
- Stage files by name. Check `git status` for strays such as `.env`, dumps and caches before committing.
- Commit messages follow the same no-dash rule as the rest of the repository.

## 4. Pull requests

A pull request is ready to merge when:

1. Hygiene_CI is green: dash check, root allow-list, file and function limits, config access, router placement, import layering, dependency register, license scan, secret scan, legacy-name scan.
2. Tests for the change pass, including property tests where the task calls for them.
3. Documentation touched by the change is updated.
4. A migration, if present, extends the single linear Alembic chain and has been run up and down against seeded data.

## 5. Versioning

- `0.x.y` while the milestone plan is in progress. `1.0.0` is cut after the final acceptance milestone passes.
- MAJOR for incompatible API or schema changes, MINOR for backward-compatible features, PATCH for fixes.
- Every released version has a CHANGELOG entry. The legacy product name may appear in CHANGELOG entries only.

## 6. Release steps

1. Confirm the acceptance evidence for the milestone is recorded in `acceptance-evidence/`.
2. Update `VERSION` and `CHANGELOG.md`.
3. Run the full hygiene and test suites.
4. Tag `v<version>` on `main`, annotated.
5. Build images from the tag and record their digests with the release.

## 7. Data safety in releases

- A release that includes a migration requires a verified backup (`scripts/backup_db.py`) taken shortly before deploy. `scripts/require_verified_backup.py` enforces this in the deploy path.
- Rollback means restoring from the verified backup or running the migration's documented `downgrade()`. Both are tested before release.
- Release steps never remove or recreate an existing database volume.

## 8. Supply chain

- Dependencies are added only with a register row and an approved license.
- Versions are pinned. Upgrades are separate commits that note the changelog of the upgraded package.
- Components marked avoid in the register do not enter any image.
- The secret scan runs on every pull request.
## 9. Naming
Folders are `loom-api/`, `loom-mcp/`, `loom-console/`, `loom-gateway/`, `loom-agent/` and `loom-common/`. Each component keeps its capability packages directly in its own `src/` folder (no `src/loom/`, `src/loom_mcp/` and so on). The one shared package is `loom_common`, copied into other images at build time. The scheduler entrypoint is `python -m scheduler`.

Settings use the `LOOM_` prefix. `docker-compose.yml` and the host scripts also accept the variable names of the legacy system as fallbacks, because the existing `.env` still uses them. The only allowed mention of the legacy name is in `CHANGELOG.md` and those fallback names (see `[legacy_name]` in `hygiene/limits.toml`).

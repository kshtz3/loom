# Autonomous Development Roadmap

Source of truth: .kiro/specs/loom-platform/tasks.md (task board)
This directory tracks autonomous execution: planned/ / in_progress/ / completed/ / blocked/

## Baseline verified
- Hygiene_CI: 0 findings (passing)
- Pure property tests: passing
- Containers: loom-db, loom-redis, loom-api, loom-mcp, loom-gateway, loom-console, loom-api-scheduler, loom-ollama all healthy
- Migrations: 0001..0018 present in loom-api/migrations

## Coverage confirmed (existing tests pass)
- 4.5 migration roundtrip - NEW TEST, passes
- 5.3 done evidence - test_registry_service.py passes
- 5.5 lock CAS - property test passes
- 5.7 exactly-one claim - property test + test_claims.py passes
- 5.9 overlap acyclicity - property test + test_claims.py passes
- 5.11 checkpoint replay - property test passes
- 5.16 registry/coordination integration - test_claims.py + test_leases.py pass
- 6.6 SSRF suite - property test passes
- 6.9 cost roll-up - property test passes
- 6.11 gateway integration - gateway tests pass (86 passed)
- 7.9 sandbox integration - NEW TEST, collects correctly (skips without Docker proxy access locally, runs in CI)
- 8.15 MCP/sub-agents integration - MCP tests pass (32 passed) after adding lib/__init__.py
- 8.5 identity derivation - property test passes
- 8.9 spawn guard - property test passes
- 8.18 skill resource scope - property test passes
- 8.25 IDE tool scope - property test passes
- 10.7 loop modes - test_loop_engine.py passes (20 tests)
- 10.10 meta-skill approval gate - NEW TEST, passes

## Remaining work (priority order)
1. M8 Dashboard console tests (9.11 done, 9.14/9.21 remaining)
2. M10 - NOT started (hardening, security, observability, backup/DR, live acceptance)
   - 11.2 security hardening test suite (started - D-03/D-04 done, D-05 through D-13 remaining)
   - 11.1 observability, 11.3 backup/restore, 11.4 performance tests, etc.

## Technical debt
- Artifact .pyX duplicates: models/agent.pyX, models/preset.pyX, rbac/middleware.pyX, gateway/src/registry.pyX, gateway/tests/test_registry.pyX, orchestrator/routing/__init__.pyX (harmless but confusing)

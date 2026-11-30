# Autonomous Development Roadmap

Source of truth: `.kiro/specs/loom-platform/tasks.md` (task board)
This directory tracks autonomous execution: planned/ / in_progress/ / completed/ / blocked/

## Baseline verified
- Hygiene_CI: 0 findings (passing)
- Pure property tests: passing
- Containers: loom-db, loom-redis, loom-api, loom-mcp, loom-gateway, loom-console, loom-api-scheduler, loom-ollama all healthy
- Migrations: 0001..0018 present in loom-api/migrations

## Coverage confirmed (existing tests pass)
- 4.5 migration roundtrip — NEW TEST, passes
- 5.3 done evidence — test_registry_service.py passes
- 5.5 lock CAS — property test passes
- 5.7 exactly-one claim — property test + test_claims.py passes
- 5.9 overlap acyclicity — property test + test_claims.py passes
- 5.11 checkpoint replay — property test passes
- 5.16 registry/coordination integration — test_claims.py + test_leases.py pass
- 6.6 SSRF suite — property test passes
- 6.9 cost roll-up — property test passes
- 6.11 gateway integration — gateway tests pass (86 passed)
- 8.5 identity derivation — property test passes
- 8.9 spawn guard — property test passes
- 8.18 skill resource scope — property test passes
- 8.25 IDE tool scope — property test passes
- 10.7 loop modes — test_loop_engine.py passes (20 tests)

## Remaining work (priority order)
1. 7.9 sandbox integration tests (Docker available)
2. 8.15 MCP/sub-agents integration tests
3. 10.10 meta-skill approval gate unit tests
4. M8 Dashboard — entire milestone NOT started (console shell, Kanban, Git, terminal, files, screenshots + tests 9.11/9.14/9.21)
5. M9 — NOT started (Knowledge_Store done, 10.10 meta-skill gate, loop)
6. M10 — NOT started (hardening, security, observability, backup/DR, live acceptance)

## Technical debt
- Artifact `.pyX` duplicates: models/agent.pyX, models/preset.pyX, rbac/middleware.pyX, gateway/src/registry.pyX, gateway/tests/test_registry.pyX, orchestrator/routing/__init__.pyX (harmless but confusing)

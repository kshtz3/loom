# ADR-010: Frontend Stack Consolidation (React + TypeScript + Vite)

Status: Accepted (Supersedes ADR-005; extended for Tauri v2 Desktop IDE by ADR-013)

## Context

`ADR-005` originally specified vanilla ES modules and Web Components for `loom-console`, while Task `9.1` and the live `loom-console/` codebase implemented a React 18 + TypeScript + Vite SPA with Vitest and CSS design-token stylesheets. Maintaining contradictory specs creates drift between architecture docs and implementation, and manual DOM reconciliation scales poorly across Loom's real-time Swarm Roster, Append-Only Message Board, Trajectory Graph, and Artifact Inspector surfaces.

## Decision

Standardize `loom-console` permanently on React + TypeScript + Vite with OpenAPI-generated TypeScript clients (`openapi-typescript` + `openapi-fetch`) and `fetch()`-based authenticated Server-Sent Events (`Authorization: Bearer` + `Last-Event-ID`). Consolidate all console routes into four project-centric command surfaces (`/command`, `/projects/:id`, `/approvals`, `/governance`) with zero mocked UI state.

Consequences:
- Native browser `EventSource` with query-string tokens is forbidden; all streaming uses `fetch()`-based SSE.
- TypeScript types must be regenerated from FastAPI `openapi.json` in CI so backend/frontend schema drift fails at compile time.
- Legacy vanilla JS scaffolding or contradictory references to unbundled Web Components are retired.

## Alternatives

- Keep `ADR-005` (Vanilla JS + Web Components): rejected due to higher manual DOM maintenance across complex multi-agent state and lack of compile-time OpenAPI type safety.
- Mix React and Vanilla Web Components: rejected to avoid dual state stores and inconsistent accessibility/styling behavior.

## License notes

React, TypeScript, Vite, Vitest, `openapi-typescript`, and `openapi-fetch` are MIT-licensed and compatible with `.agents/approved_licenses.txt`.

## Revisit trigger

Revisit only if browser runtime constraints require zero-build static ES modules or if `loom-console` is replaced by a different compiled web framework.

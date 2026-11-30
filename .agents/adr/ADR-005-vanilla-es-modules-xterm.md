# ADR-005: Vanilla ES modules for the console, xterm.js for terminals

Status: Accepted

## Context

The binding requirement fixes the console as vanilla JavaScript ES modules with no build step, overridable only by an ADR. The console needs lists, forms, a kanban board, log and terminal streams and a diff view. No technical blocker to the default was found during design, so this ADR confirms the default and does not override it.

## Decision

Build the console from ES modules and hand-written Web Components with no bundler or transpiler. Use `xterm.js` as a leaf dependency for terminal emulation, loaded as a static asset. Render diffs with a small original diff-to-HTML module.

## Alternatives

- React, Vue or Svelte with a build step. Rejected for v1: adds a toolchain and supply-chain surface that the screen complexity does not justify.
- Writing a terminal emulator. Rejected: escape-sequence parsing is costly to get right and xterm.js is mature.
- A third-party diff viewer bundle. Rejected: the computation is simple enough to own, and a bundle would break the no-build-step rule.

## License notes

`xterm.js` is MIT licensed and recorded in the dependency register. UI build toolchains are recorded as avoid.

## Revisit trigger

Reopen if a console feature cannot be delivered with Web Components and ES modules without duplicating more than a defined amount of state-management code, or if xterm.js stops receiving security fixes.

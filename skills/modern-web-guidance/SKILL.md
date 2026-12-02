---
name: modern-web-guidance
description: Guides frontend agents to use modern native web platform primitives (HTML dialog, Popover API, CSS Anchor Positioning, View Transitions, Container Queries) and strict WCAG accessibility instead of legacy JS/z-index workarounds. Use when building or reviewing UI components, menus, modals, tooltips, or responsive layouts. Do NOT use for backend Python services or database migrations.
license: in-house
metadata:
  owner: loom-frontend
  version: "1.0.0"
  telemetry: disabled
---

# Modern Web Guidance (Lookup-First Frontend Skill)

## Core Principles
1. **Lookup-First Before Coding:** Consult this skill before writing any modal, popover, dropdown, tooltip, or layout CSS.
2. **Zero Telemetry:** Never enable third-party skill telemetry; operate with `DISABLE_TELEMETRY=1` and zero outbound tracking.
3. **Native Platform Primitives Over JS/z-index Hacks:**
   - **Modals & Drawers:** Prefer native HTML `<dialog>` (`showModal()`, `::backdrop`, built-in Escape/focus-trap semantics) over manual portal + `z-index` overlays.
   - **Popovers, Menus & Tooltips:** Prefer the HTML **Popover API** (`popover="auto"`, `popovertarget`, `:popover-open`, top-layer promotion) over `22x addEventListener` outside-click boilerplate and `z-index` stacking hacks.
   - **Floating Positioning:** Prefer **CSS Anchor Positioning** (`anchor-name`, `position-anchor`, `position-area`, `@position-try`) with clean fallbacks instead of heavy JS positioning math.
   - **Responsive Components:** Prefer **CSS Container Queries** (`container-type: inline-size`, `@container`) for modular cards/panels alongside viewport media queries.
   - **State Transitions:** Use **View Transitions** (`@view-transition`, `startViewTransition` with `prefers-reduced-motion` respect) for smooth state changes.
4. **Accessibility & Contrast Gate (15/15 A11y):**
   - Full keyboard navigation (`Tab`, `Enter`, `Space`, `Escape`, `ArrowUp`/`ArrowDown`).
   - Explicit `aria-label`, `aria-expanded`, `aria-haspopup`, and `role` attributes.
   - Zero inline CSS (`style=`, `.style.*`, `cssText`) per Loom Console rules.

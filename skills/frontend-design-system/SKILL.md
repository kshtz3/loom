---
name: frontend-design-system
description: Anti-slop UI/UX pipeline combining Frontend Design direction, Taste/Pro-Max styling, and Impeccable/Web Design Guidelines auditing.
license: in-house
---

# Frontend Design System & Anti-Slop Pipeline

Build with **Frontend Design** -> style with **Taste + UI/UX Pro Max** -> check with **Impeccable + Web Design Guidelines**.

1. **Intentional Design Direction**: Commit to a cohesive theme palette (`tokens.css`) and strict 8px spacing grid (`4/8/16/24/32/48px`). Never use generic default gradients or unaligned gaps.
2. **Border Restraint & Input Contrast**: Separate groups with spacing (`--space-4`) and surface shifts (`--surface-subtle` / `--surface-item`) instead of boxing every element. Keep subtle dividers at 6-8% opacity (`--line-subtle`), avoid vertical table lines, reserve crisp borders for focus/selection/dirty states, and keep form input borders (`--input-border`) at `>= 3:1` contrast (WCAG 1.4.11).
3. **Optical Button & Icon Geometry**: Define `--btn-py` and `--btn-px` on buttons and size inline icons with `height: 1lh; aspect-ratio: 1;` plus `calc(var(--btn-py) - var(--btn-px))` edge compensation so icon-to-border spacing matches vertical padding as font size scales.
4. **Symmetry & Proportions**: Use the Golden Ratio (`61.8% / 38.2%`) for primary workspace vs inspector splits, uniform card padding, and aligned header/action controls.
5. **Functional Interruptible Motion**: Give buttons, chips, tabs, and loop pills tactile active states (`scale(0.98)`) and interruptible CSS transitions (`var(--ease-out)`), respecting `prefers-reduced-motion`. Skip decorative gimmicks (magnetic buttons, mouse spotlights) in operator consoles.
6. **Zero Inline CSS & Accessibility**: Keep all styling in `loom-console/css/` (`tokens.css`, `base.css`, `components.css`, `views.css`). Verify semantic landmarks, keyboard navigation (`Ctrl+K`), contrast ratios across all themes, and responsive mobile-first grids.
7. **Browser Verification**: Inspect rendered views at desktop and mobile viewports before shipping.

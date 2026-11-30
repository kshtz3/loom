---
name: frontend-design-system
description: Anti-slop UI/UX pipeline combining Frontend Design direction, Taste/Pro-Max styling, and Impeccable/Web Design Guidelines auditing.
license: in-house
---

# Frontend Design System & Anti-Slop Pipeline

Build with **Frontend Design** -> style with **Taste + UI/UX Pro Max** -> check with **Impeccable + Web Design Guidelines**.

1. **Intentional Design Direction**: Commit to a cohesive theme palette (`tokens.css`) and strict 8px spacing grid (`4/8/16/24/32/48px`). Never use generic default gradients or unaligned gaps.
2. **Symmetry & Proportions**: Use the Golden Ratio (`61.8% / 38.2%`) for primary workspace vs inspector splits, uniform card padding, and aligned header/action controls.
3. **Interactive Polish**: Give buttons tactile hover/active states (`translateY(-1px)` / `scale(0.98)`), clear focus-visible rings, and custom-styled dropdowns (`.select-wrap`) with crisp chevrons.
4. **Zero Inline CSS & Accessibility**: Keep all styling in `loom-console/css/` (`tokens.css`, `base.css`, `components.css`, `views.css`). Verify semantic landmarks, keyboard navigation (`Ctrl+K`), contrast ratios across all themes, and responsive mobile-first grids.
5. **Browser Verification**: Inspect rendered views at desktop and mobile viewports before shipping.

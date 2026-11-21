// Side drawer (one at a time): role="dialog", aria-modal, focus trap, Escape or backdrop to close,
// focus returned to the opener. Created lazily on document.body.
import { h, mount } from "./dom.js";
import { trapFocus, focusInitial, restoreFocus, labelFromHeading, runCleanups } from "./modal.js";
import { loading, errorState } from "./states.js";

let current = null;

function teardown(restore) {
  const state = current;
  if (!state) return;
  current = null;
  state.untrap();
  runCleanups(state.cleanups);
  state.backdrop.remove();
  state.panel.remove();
  if (restore) restoreFocus(state.opener);
}

export function closeDrawer() {
  teardown(true);
}

export function isDrawerOpen() {
  return current !== null;
}

function show(state, content, label) {
  mount(state.panel, content);
  labelFromHeading(state.panel, label);
  const active = document.activeElement;
  if (active === state.panel || !state.panel.contains(active)) focusInitial(state.panel);
}

function renderInto(state, renderFn, label) {
  const close = () => {
    if (current === state) closeDrawer();
  };
  const onCleanup = (fn) => state.cleanups.push(fn);
  let result;
  try {
    result = renderFn(close, onCleanup);
  } catch (err) {
    result = Promise.reject(err);
  }
  if (!result || typeof result.then !== "function") {
    show(state, result, label);
    return;
  }
  show(state, [drawerHead(label, close), loading()], label);
  const retry = () => {
    runCleanups(state.cleanups);
    renderInto(state, renderFn, label);
  };
  result.then(
    (content) => {
      if (current === state) show(state, content, label);
    },
    (err) => {
      if (current === state) show(state, [drawerHead(label, close), errorState(err, retry)], label);
    },
  );
}

// renderFn(close, onCleanup) returns the drawer content (node, string, array) or a Promise of it.
// While a Promise is pending the drawer shows a loading state; a rejection shows an error state
// with Retry. Opening a drawer while one is open replaces it and keeps the original opener.
export function openDrawer(renderFn, { label = "Details" } = {}) {
  const opener = current ? current.opener : document.activeElement;
  teardown(false);
  const panel = h("aside", { class: "card drawer", role: "dialog", "aria-modal": "true", tabindex: "-1" });
  const backdrop = h("div", { class: "drawer-backdrop", onClick: () => closeDrawer() });
  const state = { panel, backdrop, opener, cleanups: [], untrap: trapFocus(panel) };
  current = state;
  panel.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    event.stopPropagation();
    if (current === state) closeDrawer();
  });
  document.body.append(backdrop, panel);
  renderInto(state, renderFn, label);
  return { element: panel, close: () => current === state && closeDrawer() };
}

// Standard drawer header: title, optional action nodes, and a Close button.
export function drawerHead(title, close = closeDrawer, ...actions) {
  return h(
    "div",
    { class: "drawer-head" },
    h("h2", null, title),
    h(
      "div",
      { class: "row" },
      ...actions,
      h("button", { class: "btn ghost small", type: "button", "aria-label": "Close drawer", onClick: () => close() }, "Close"),
    ),
  );
}

// Titled drawer section.
export function drawerSection(title, ...children) {
  return h("section", { class: "drawer-section" }, h("h3", null, title), ...children);
}

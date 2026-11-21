// Modal dialogs in #modal-root: role="dialog", aria-modal, focus trap, Escape to close,
// and focus returned to the element that was focused when the dialog opened.
import { h, append } from "./dom.js";

const FOCUSABLE = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled]):not([type='hidden'])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "[tabindex]:not([tabindex='-1'])",
  "[contenteditable='true']",
].join(",");

let headingSeq = 0;

export function focusableIn(container) {
  return Array.from(container.querySelectorAll(FOCUSABLE)).filter(
    (el) => !el.closest("[hidden]") && el.getClientRects().length > 0,
  );
}

// Keeps Tab and Shift+Tab inside container. Returns a function that removes the trap.
export function trapFocus(container) {
  const onKey = (event) => {
    if (event.key !== "Tab") return;
    const items = focusableIn(container);
    if (!items.length) {
      event.preventDefault();
      container.focus();
      return;
    }
    const active = document.activeElement;
    const outside = active === container || !container.contains(active);
    if (event.shiftKey && (outside || active === items[0])) {
      event.preventDefault();
      items[items.length - 1].focus();
    } else if (!event.shiftKey && (outside || active === items[items.length - 1])) {
      event.preventDefault();
      items[0].focus();
    }
  };
  container.addEventListener("keydown", onKey);
  return () => container.removeEventListener("keydown", onKey);
}

// Focuses [data-autofocus] or [autofocus], else the first focusable element, else the container.
export function focusInitial(container) {
  const preferred = container.querySelector("[data-autofocus], [autofocus]");
  const target = preferred || focusableIn(container)[0] || container;
  target.focus();
}

export function restoreFocus(el) {
  if (el && el.isConnected && typeof el.focus === "function" && el !== document.body) {
    el.focus();
    return;
  }
  const main = document.getElementById("main");
  if (main) main.focus();
}

// Labels a dialog by its first heading, or by the fallback text when it has none.
export function labelFromHeading(dialog, fallback) {
  const heading = dialog.querySelector("h1, h2, h3");
  if (heading) {
    if (!heading.id) heading.id = `dialog-title-${++headingSeq}`;
    dialog.removeAttribute("aria-label");
    dialog.setAttribute("aria-labelledby", heading.id);
  } else {
    dialog.removeAttribute("aria-labelledby");
    dialog.setAttribute("aria-label", fallback);
  }
}

export function runCleanups(list) {
  for (const fn of list.splice(0)) {
    try {
      fn();
    } catch (err) {
      console.error("cleanup failed", err);
    }
  }
}

function modalRoot() {
  let root = document.getElementById("modal-root");
  if (!root) {
    root = h("div", { id: "modal-root" });
    document.body.appendChild(root);
  }
  return root;
}

function wireDismiss(backdrop, dialog, close, dismissible) {
  dialog.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    event.stopPropagation();
    if (dismissible) close(undefined);
  });
  if (!dismissible) return;
  let downOnBackdrop = false;
  backdrop.addEventListener("mousedown", (event) => {
    downOnBackdrop = event.target === backdrop;
  });
  backdrop.addEventListener("click", (event) => {
    if (downOnBackdrop && event.target === backdrop) close(undefined);
  });
}

// renderFn(close, onCleanup) returns the dialog content (node, string or array).
// close(value) closes the dialog and resolves `done` with value; Escape and backdrop click
// resolve it with undefined. Returns {element, close, done}.
export function modal(renderFn, { label = "Dialog", dismissible = true } = {}) {
  const opener = document.activeElement;
  const cleanups = [];
  let settle;
  const done = new Promise((resolve) => {
    settle = resolve;
  });
  const dialog = h("div", { class: "card modal", role: "dialog", "aria-modal": "true", tabindex: "-1" });
  const backdrop = h("div", { class: "modal-backdrop" }, dialog);
  let open = true;
  let untrap = () => {};
  const close = (value) => {
    if (!open) return;
    open = false;
    untrap();
    runCleanups(cleanups);
    backdrop.remove();
    restoreFocus(opener);
    settle(value);
  };
  append(dialog, renderFn(close, (fn) => cleanups.push(fn)));
  labelFromHeading(dialog, label);
  wireDismiss(backdrop, dialog, close, dismissible);
  untrap = trapFocus(dialog);
  modalRoot().appendChild(backdrop);
  focusInitial(dialog);
  return { element: dialog, close, done };
}

// Confirmation that names the target. Resolves true only when the Operator confirms.
export function confirmAction({ title, target, verb = "Confirm", detail, danger = true } = {}) {
  const targetText = target === null || target === undefined ? "" : String(target);
  const { done } = modal((close) => [
    h("div", { class: "stack" },
      h("h2", null, title || verb),
      h("p", null, "Target: ", h("strong", { class: "mono" }, targetText)),
      detail ? h("p", { class: "muted" }, detail) : null,
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", type: "button", "data-autofocus": true, onClick: () => close(false) }, "Cancel"),
        h("button", {
          class: danger ? "btn danger" : "btn primary",
          type: "button",
          "aria-label": `${verb} ${targetText}`.trim(),
          onClick: () => close(true),
        }, verb),
      ),
    ),
  ], { label: title || verb });
  return done.then((value) => value === true);
}

function promptForm(close, opts) {
  const { title, label, secret, value, placeholder, submitLabel, help, dismissible } = opts;
  const input = h("input", {
    type: secret ? "password" : "text",
    name: "value",
    required: true,
    autocomplete: "off",
    spellcheck: "false",
    "data-autofocus": true,
    placeholder: placeholder || undefined,
    value: value || "",
  });
  const onSubmit = (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (text) close(text);
    else input.focus();
  };
  return h("form", { class: "stack", onSubmit },
    h("h2", null, title),
    h("label", { class: "field" }, h("span", null, label), input, help ? h("small", null, help) : null),
    h("div", { class: "row end" },
      dismissible ? h("button", { class: "btn ghost", type: "button", onClick: () => close(null) }, "Cancel") : null,
      h("button", { class: "btn primary", type: "submit" }, submitLabel),
    ),
  );
}

// Text prompt. Resolves the trimmed non-empty string, or null when cancelled.
export function promptText({
  title = "Enter a value",
  label = "Value",
  secret = false,
  value = "",
  placeholder = "",
  submitLabel = "Save",
  help = "",
  dismissible = true,
} = {}) {
  const opts = { title, label, secret, value, placeholder, submitLabel, help, dismissible };
  const { done } = modal((close) => promptForm(close, opts), { label: title, dismissible });
  return done.then((result) => (typeof result === "string" ? result : null));
}

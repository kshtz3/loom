// Toast notifications inside the #toasts aria-live region (created lazily when missing).
import { h } from "./dom.js";

const KIND_CLASS = {
  info: "",
  good: "good",
  success: "good",
  ok: "good",
  bad: "bad",
  error: "bad",
  warn: "warn",
  warning: "warn",
};
const PREFIX = { bad: "Error: ", warn: "Warning: " };
const DURATION = { bad: 8000, warn: 6000 };
const DEFAULT_DURATION = 4000;
const MAX_TOASTS = 5;

function region() {
  let el = document.getElementById("toasts");
  if (!el) {
    el = h("div", { id: "toasts", class: "toasts", "aria-live": "polite" });
    document.body.appendChild(el);
  }
  return el;
}

function textOf(message) {
  if (message instanceof Error) return message.message;
  return message === null || message === undefined ? "" : String(message);
}

// kind: "info" (default), "good" or "success", "bad" or "error", "warn".
// Returns a function that dismisses the toast early.
export function toast(message, kind = "info", { timeout } = {}) {
  const cls = KIND_CLASS[kind] ?? "";
  const duration = timeout ?? DURATION[cls] ?? DEFAULT_DURATION;
  let timer = null;
  const node = h("div", { class: ["toast", cls] });
  const dismiss = () => {
    clearTimeout(timer);
    node.remove();
  };
  const start = () => {
    clearTimeout(timer);
    if (duration > 0) timer = setTimeout(dismiss, duration);
  };
  node.append(
    h(
      "div",
      { class: "row" },
      h("span", { class: "spacer" }, PREFIX[cls] ? h("strong", null, PREFIX[cls]) : null, textOf(message)),
      h(
        "button",
        { class: "btn ghost small", type: "button", "aria-label": "Dismiss notification", onClick: dismiss },
        "Dismiss",
      ),
    ),
  );
  node.addEventListener("mouseenter", () => clearTimeout(timer));
  node.addEventListener("mouseleave", start);
  const host = region();
  host.appendChild(node);
  while (host.children.length > MAX_TOASTS) host.firstElementChild.remove();
  start();
  return dismiss;
}

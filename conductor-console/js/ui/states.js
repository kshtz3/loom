// Shared view states: empty, error with retry, and loading. Text is always set through dom.js.
import { h } from "./dom.js";

function messageOf(err) {
  if (err === null || err === undefined) return "Something went wrong.";
  if (typeof err === "string") return err;
  if (typeof err.message === "string" && err.message) return err.message;
  return String(err);
}

// what: what the view shows. how: how to populate it (string, node or array of nodes).
export function emptyState(what, how) {
  return h(
    "div",
    { class: "empty" },
    h("p", null, what),
    how ? h("span", { class: "how" }, how) : null,
  );
}

// err: a message string, an Error or an ApiError. retry: optional function called by the Retry button.
export function errorState(err, retry) {
  const children = [h("span", null, messageOf(err))];
  if (typeof retry === "function") {
    children.push(
      h("button", { class: "btn small", type: "button", onClick: () => retry() }, "Retry"),
    );
  }
  return h("div", { class: "error-state", role: "alert" }, children);
}

export function loading(label = "Loading...") {
  return h(
    "div",
    { class: "loading", role: "status" },
    h("span", { class: "spinner", "aria-hidden": "true" }),
    h("span", null, label),
  );
}

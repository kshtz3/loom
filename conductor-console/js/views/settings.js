// Settings view: runtime settings with ranges, edited via PATCH /api/settings.
// GET /api/settings returns {values, ranges}.
import { get, patch } from "../core/api.js";
import { humanize } from "../core/format.js";
import { h, mount } from "../ui/dom.js";
import { errorState, loading, emptyState } from "../ui/states.js";
import { cardHead, navLink } from "./command-panels.js";
import { toast } from "../ui/toast.js";

const BOOL_KEYS = ["review_enabled", "emergency_stop"];

export async function render(root, params) {
  mount(root, loading("Loading settings..."));

  async function load() {
    try {
      const data = await get("/api/settings");
      const values = (data && data.values) || {};
      const ranges = (data && data.ranges) || {};
      mount(root,
        h("div", { class: "stack" },
          h("div", { class: "view-head" },
            h("div", null,
              h("h1", null, "Settings"),
              h("p", null, "Runtime settings editable from the console. Integer settings are clamped to their ranges."))),
          h("div", { class: "card" },
            Object.keys(values).length
              ? h("div", { class: "list" }, Object.entries(values).map(([key]) => settingRow(key, values[key], ranges[key])))
              : emptyState("No settings yet.", "Settings appear once the orchestrator writes them."))),
          navLink("#/command", "Command Center")));
    } catch (err) {
      mount(root, errorState(`Could not load settings: ${err.message || err}`));
    }
  }

  await load();
  return () => {};

  function settingRow(key, value, range) {
    const isBool = BOOL_KEYS.includes(key);
    const lo = range && range[0] !== undefined ? range[0] : null;
    const hi = range && range[1] !== undefined ? range[1] : null;
    let input;
    if (isBool) {
      input = h("input", { type: "checkbox", checked: Boolean(value) });
    } else {
      input = h("input", { type: "number", value: String(value ?? ""), min: lo ? String(lo) : undefined, max: hi ? String(hi) : undefined, step: "1" });
    }
    const save = h("button", { class: "btn small", type: "button" }, "Save");
    save.addEventListener("click", async () => {
      save.disabled = true;
      try {
        let next = value;
        if (isBool) next = input.checked;
        else next = Number(input.value);
        await patch("/api/settings", { [key]: next });
        load();
        toast(`Setting ${key} saved.`, "good");
      } catch (err) {
        save.disabled = false;
        toast(`Could not save ${key}: ${err.message || err}`, "bad");
      }
    });
    const rangeText = lo !== null && hi !== null ? ` (${lo}–${hi})` : "";
    return h("div", { class: "item" },
      h("div", { class: "grow" },
        h("div", { class: "title" }, humanize(key) + rangeText),
        h("div", { class: "meta" }, `Current: ${value === undefined ? "—" : String(value)}`)),
      h("div", { class: "entity-actions" }, input, save));
  }
}